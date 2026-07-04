# rq1_analysis.R — RQ1: Em que medida as práticas de CI diferem entre
# projetos ML e non-ML?
#
# Método: mediana por projeto → MWW + Cliff's delta, por tamanho e métrica
#
# Saída: output/rq1_results.csv  +  output/rq1_boxplots.pdf
#
# Execute a partir da raiz do projeto:
#   Rscript analysis/rq1_analysis.R

user_lib <- Sys.getenv("R_LIBS_USER", unset = path.expand("~/R/library"))
if (dir.exists(user_lib)) .libPaths(c(user_lib, .libPaths()))

library(tidyverse)
library(effsize)

# ── Caminhos ──────────────────────────────────────────────────────────────
METRICS_FILE  <- "output/metrics_monthly.csv"
PROJECTS_FILE <- "output/projects_filtered.csv"
OUT_CSV       <- "output/rq1_results.csv"
OUT_PDF       <- "output/rq1_boxplots.pdf"

# ── Carregar dados ─────────────────────────────────────────────────────────
cat("Carregando dados...\n")
metrics  <- read_csv(METRICS_FILE,  show_col_types = FALSE)
projects <- read_csv(PROJECTS_FILE, show_col_types = FALSE)

# Junta size_category ao dataset de métricas
data <- metrics %>%
  left_join(projects %>% select(repo, size_category), by = "repo") %>%
  filter(!is.na(size_category), size_category != "unknown", size_category != "") %>%
  mutate(build_duration_median = build_duration_median * 60)

cat(sprintf("Projetos com tamanho conhecido: %d\n",
            n_distinct(data$repo)))

# ── Mediana por projeto (reduz séries mensais a 1 linha por projeto) ───────
project_medians <- data %>%
  group_by(repo, category, size_category) %>%
  summarise(
    commit_activity       = median(commit_activity,       na.rm = TRUE),
    build_duration_median = median(build_duration_median, na.rm = TRUE),
    time_to_fix_median    = median(time_to_fix_median,    na.rm = TRUE),
    test_coverage         = median(test_coverage,         na.rm = TRUE),
    .groups = "drop"
  )

cat(sprintf("Projetos na análise: ML=%d | non-ML=%d\n",
            sum(project_medians$category == "ML"),
            sum(project_medians$category == "non-ML")))

# ── Interpretação Cliff's delta (Romano et al.) ────────────────────────────
interpret_cliff <- function(d) {
  d <- abs(d)
  case_when(
    d < 0.147 ~ "negligível",
    d < 0.330 ~ "pequeno",
    d < 0.474 ~ "médio",
    TRUE       ~ "grande"
  )
}

# ── Função de teste para uma combinação tamanho × métrica ─────────────────
run_test <- function(df, sz, metric_col) {
  df_sz  <- if (sz == "ALL") df else filter(df, size_category == sz)
  ml     <- df_sz %>% filter(category == "ML")     %>% pull(all_of(metric_col)) %>% na.omit()
  nonml  <- df_sz %>% filter(category == "non-ML") %>% pull(all_of(metric_col)) %>% na.omit()

  if (length(ml) < 3 || length(nonml) < 3) {
    return(tibble(
      size = sz, metric = metric_col,
      n_ml = length(ml), n_nonml = length(nonml),
      median_ml = NA_real_, median_nonml = NA_real_,
      p_value = NA_real_, cliff_delta = NA_real_, effect_size = NA_character_
    ))
  }

  mww <- wilcox.test(ml, nonml, exact = FALSE)
  cd  <- cliff.delta(ml, nonml)

  tibble(
    size         = sz,
    metric       = metric_col,
    n_ml         = length(ml),
    n_nonml      = length(nonml),
    median_ml    = round(median(ml),    3),
    median_nonml = round(median(nonml), 3),
    p_value      = round(mww$p.value,   4),
    cliff_delta  = round(cd$estimate,   3),
    effect_size  = interpret_cliff(cd$estimate)
  )
}

# ── Rodar todos os testes ─────────────────────────────────────────────────
metric_cols <- c(
  "commit_activity",
  "build_duration_median",
  "time_to_fix_median",
  "test_coverage"
)

size_levels <- c("small", "medium", "large", "ALL")

results <- map_dfr(size_levels, function(sz) {
  map_dfr(metric_cols, function(m) run_test(project_medians, sz, m))
})

# ── Imprimir resultado ─────────────────────────────────────────────────────
cat("\n══ RQ1 — Resultados ══\n\n")
results %>%
  mutate(sig = if_else(!is.na(p_value) & p_value < 0.05, "*", "")) %>%
  print(n = Inf, width = Inf)

write_csv(results, OUT_CSV)
cat(sprintf("\nTabela salva em %s\n", OUT_CSV))

# ── Boxplots ───────────────────────────────────────────────────────────────
library(patchwork)

metric_labels <- c(
  commit_activity       = "Proporcao de dias com commit (d)",
  build_duration_median = "Duracao de build (s)",
  time_to_fix_median    = "Tempo p/ correcao (h)",
  test_coverage         = "Cobertura de testes (%)"
)

base_data <- project_medians %>%
  filter(size_category %in% c("small", "medium", "large")) %>%
  mutate(
    size_category = factor(size_category, levels = c("small", "medium", "large"),
                           labels = c("Pequeno", "Medio", "Grande")),
    category = factor(category, levels = c("ML", "non-ML"))
  )

fill_scale <- scale_fill_manual(values = c("ML" = "#4E79A7", "non-ML" = "#F28E2B"))
box_theme <- theme_bw(base_size = 11) +
  theme(strip.background = element_rect(fill = "grey90"), legend.position = "none")

make_panel <- function(col, ylabel, cap_quantile = 1, scale_factor = 1, y_breaks = NULL) {
  df <- base_data %>%
    select(category, size_category, value = all_of(col)) %>%
    filter(!is.na(value)) %>%
    mutate(value = value * scale_factor)

  if (cap_quantile < 1) {
    cap <- quantile(df$value, cap_quantile, na.rm = TRUE)
    df  <- df %>% mutate(value = pmin(value, cap))
  }

  p <- ggplot(df, aes(x = category, y = value, fill = category)) +
    geom_boxplot(outlier.shape = 21, outlier.size = 1.2, width = 0.6) +
    facet_wrap(~ size_category, nrow = 1) +
    fill_scale +
    labs(x = NULL, y = ylabel) +
    box_theme

  if (!is.null(y_breaks)) {
    p <- p + scale_y_continuous(breaks = y_breaks, limits = c(0, max(y_breaks)))
  }
  p
}

p1 <- make_panel("commit_activity", metric_labels["commit_activity"],
                 scale_factor = 31, y_breaks = c(0, 6, 12, 18, 24, 31))
p2 <- make_panel("build_duration_median", metric_labels["build_duration_median"], cap_quantile = 0.95)
p3 <- make_panel("time_to_fix_median",    metric_labels["time_to_fix_median"],    cap_quantile = 0.95)
p4 <- make_panel("test_coverage",         metric_labels["test_coverage"])

p4_legend <- p4 + theme(legend.position = "bottom",
                        legend.title    = element_blank())

p <- (p1 / p2 / p3 / p4_legend) +
  plot_annotation(
    title = "RQ1 - Metricas de CI: ML vs non-ML por tamanho de projeto"
  )

ggsave(OUT_PDF, p, width = 10, height = 12)
cat(sprintf("Boxplots salvos em %s\n", OUT_PDF))
