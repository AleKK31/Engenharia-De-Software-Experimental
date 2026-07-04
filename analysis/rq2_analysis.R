# rq2_analysis.R — RQ2: Quais são as tendências de evolução da duração de
# build e da cobertura de testes em projetos ML e non-ML?
#
# Método:
#   1. Séries temporais mensais por projeto
#   2. Distância DTW entre séries (proxy::dist)
#   3. PAM + Gap statistic (cluster::clusGap) para determinar k ótimo
#   4. Classificação automática de clusters (crescente / decrescente / estável)
#   5. Proporções ML vs non-ML por tendência
#
# Saída:
#   output/rq2_centroids_build.pdf
#   output/rq2_centroids_coverage.pdf
#   output/rq2_proportions.csv
#
# Execute a partir da raiz do projeto:
#   Rscript analysis/rq2_analysis.R

user_lib <- Sys.getenv("R_LIBS_USER", unset = path.expand("~/R/library"))
if (dir.exists(user_lib)) .libPaths(c(user_lib, .libPaths()))

suppressPackageStartupMessages({
  library(tidyverse)
  library(dtwclust)
  library(cluster)
  library(proxy)
  library(patchwork)
})

set.seed(42)

# ── Caminhos ──────────────────────────────────────────────────────────────
METRICS_FILE  <- "output/metrics_monthly.csv"
PROJECTS_FILE <- "output/projects_filtered.csv"
OUT_BUILD     <- "output/rq2_centroids_build.pdf"
OUT_COVERAGE  <- "output/rq2_centroids_coverage.pdf"
OUT_PROPS     <- "output/rq2_proportions.csv"
OUT_BARPLOT   <- "output/rq2_barplot.pdf"


# ══════════════════════════════════════════════════════════════════════════
# Funções auxiliares
# ══════════════════════════════════════════════════════════════════════════

# Prepara séries temporais: 1 lista de vetores numéricos por projeto
prepare_series <- function(df, metric_col, min_months = 6) {
  df %>%
    filter(!is.na(!!sym(metric_col))) %>%
    arrange(repo, year_month) %>%
    group_by(repo, category, size_category) %>%
    summarise(
      series   = list(!!sym(metric_col)),
      n_months = n(),
      .groups  = "drop"
    ) %>%
    filter(n_months >= min_months,
           !is.na(size_category),
           size_category != "unknown",
           size_category != "")
}

# Classifica cada centroide como crescente / decrescente / estável
classify_trends <- function(centroids) {
  map_chr(centroids, function(cen) {
    n <- length(cen)
    if (n < 3) return("estável")

    x   <- seq_len(n)
    fit <- lm(cen ~ x)
    b   <- coef(fit)[2]
    mu  <- abs(mean(cen)) + 1e-9

    if (b >  0.05 * mu) return("crescente")
    if (b < -0.05 * mu) return("decrescente")
    "estável"
  })
}

# Determina k ótimo via PAM + Gap statistic sobre matriz de distâncias DTW
find_optimal_k <- function(series_list, k_max = 8, B = 50) {
  n     <- length(series_list)
  k_max <- min(k_max, n - 1L)

  if (k_max < 2L) {
    cat("  Poucos projetos — usando k=2.\n")
    return(2L)
  }

  cat(sprintf("  Distância DTW entre %d séries...\n", n))
  dist_mat <- as.matrix(proxy::dist(series_list, method = "dtw"))

  pam_fn <- function(x, k) {
    list(cluster = pam(as.dist(x), k = k, diss = TRUE)$clustering)
  }

  cat(sprintf("  clusGap (k=2..%d, B=%d)...\n", k_max, B))
  gap <- clusGap(dist_mat, FUN = pam_fn, K.max = k_max, B = B, verbose = FALSE)

  k_opt <- maxSE(gap$Tab[, "gap"], gap$Tab[, "SE.sim"], method = "Tibs2001SEmax")
  cat(sprintf("  k ótimo: %d\n", k_opt))
  k_opt
}

# Clustering final com DBA (DTW Barycentric Averaging)
run_clustering <- function(series_df, k) {
  cat(sprintf("  tsclust com k=%d, n=%d projetos...\n", k, nrow(series_df)))
  clust <- tsclust(
    series_df$series,
    type     = "partitional",
    k        = k,
    distance = "dtw_basic",
    centroid = "dba",
    seed     = 42,
    control  = partitional_control(nrep = 1)
  )
  series_df$cluster <- clust@cluster
  list(model = clust, data = series_df)
}

# Plota centroides com rótulo de tendência
plot_centroids <- function(clust_result, metric_label, trend_labels, min_n = 10) {
  model       <- clust_result$model
  series_data <- clust_result$data
  k           <- length(model@centroids)

  centroids_df <- map_dfr(seq_len(k), function(i) {
    cen <- model@centroids[[i]]
    tibble(
      cluster    = i,
      rel_month  = seq_along(cen),
      value      = cen,
      trend      = trend_labels[i],
      n_projects = sum(series_data$cluster == i)
    )
  }) %>%
    filter(n_projects >= min_n) %>%
    mutate(
      facet_label = sprintf("Cluster %d - %s (n=%d)", cluster, trend, n_projects),
      facet_label = factor(facet_label, levels = unique(facet_label))
    )

  ggplot(centroids_df, aes(x = rel_month, y = value)) +
    geom_line(aes(color = trend), linewidth = 1.2) +
    geom_point(aes(color = trend), size = 1.8) +
    facet_wrap(~ facet_label, scales = "free_y") +
    scale_color_manual(values = c(
      "crescente"   = "#2ca02c",
      "decrescente" = "#d62728",
      "estável"     = "#1f77b4"
    )) +
    labs(
      title = paste0("RQ2 — Centroides DTW: ", metric_label),
      x     = "Mês relativo",
      y     = metric_label,
      color = "Tendência"
    ) +
    theme_bw(base_size = 11) +
    theme(
      legend.position  = "bottom",
      strip.background = element_rect(fill = "grey90")
    )
}

# Calcula proporções de projetos por tamanho e tendência para cada categoria
compute_proportions <- function(series_df, trend_labels, metric_label) {
  series_df %>%
    mutate(
      metric = metric_label,
      trend  = trend_labels[cluster]
    ) %>%
    group_by(metric, size_category, category, trend) %>%
    summarise(n = n(), .groups = "drop") %>%
    group_by(metric, size_category, category) %>%
    mutate(prop_pct = round(n / sum(n) * 100, 1)) %>%
    ungroup()
}


# ══════════════════════════════════════════════════════════════════════════
# Carregar dados
# ══════════════════════════════════════════════════════════════════════════
cat("Carregando dados...\n")
metrics  <- read_csv(METRICS_FILE,  show_col_types = FALSE)
projects <- read_csv(PROJECTS_FILE, show_col_types = FALSE)

data <- metrics %>%
  left_join(projects %>% select(repo, size_category), by = "repo")


# ══════════════════════════════════════════════════════════════════════════
# DURAÇÃO DE BUILD
# ══════════════════════════════════════════════════════════════════════════
cat("\n══ Métrica: build_duration_median ══\n")

build_series <- prepare_series(
  data %>% filter(build_duration_median > 0, build_duration_median < 1440),
  # Remove outliers absurdos (>24h = filas, não builds reais)
  "build_duration_median"
)
cat(sprintf("Projetos com ≥6 meses de dados: %d\n", nrow(build_series)))

k_build     <- find_optimal_k(build_series$series, k_max = 4, B = 50)
clust_build <- run_clustering(build_series, k_build)

trends_build <- classify_trends(clust_build$model@centroids)
cat("Tendências detectadas:", paste(seq_along(trends_build), trends_build, sep = "=", collapse = " | "), "\n")

p_build <- plot_centroids(clust_build, "Duração de build (min)", trends_build)
ggsave(OUT_BUILD, p_build, width = 10, height = 6)
cat(sprintf("Gráfico salvo em %s\n", OUT_BUILD))

props_build <- compute_proportions(clust_build$data, trends_build, "build_duration_median")


# ══════════════════════════════════════════════════════════════════════════
# COBERTURA DE TESTES
# ══════════════════════════════════════════════════════════════════════════
cat("\n══ Métrica: test_coverage ══\n")

coverage_series <- prepare_series(
  data %>% filter(test_coverage > 0),
  "test_coverage"
)
cat(sprintf("Projetos com ≥6 meses de cobertura: %d\n", nrow(coverage_series)))

if (nrow(coverage_series) >= 4) {
  k_cov     <- find_optimal_k(coverage_series$series, k_max = 4, B = 50)
  clust_cov <- run_clustering(coverage_series, k_cov)

  trends_cov <- classify_trends(clust_cov$model@centroids)
  cat("Tendências detectadas:", paste(seq_along(trends_cov), trends_cov, sep = "=", collapse = " | "), "\n")

  p_cov <- plot_centroids(clust_cov, "Cobertura de testes (%)", trends_cov)
  ggsave(OUT_COVERAGE, p_cov, width = 10, height = 6)
  cat(sprintf("Gráfico salvo em %s\n", OUT_COVERAGE))

  props_cov <- compute_proportions(clust_cov$data, trends_cov, "test_coverage")
} else {
  cat("Projetos insuficientes — pulando cobertura.\n")
  props_cov <- tibble()
}


# ══════════════════════════════════════════════════════════════════════════
# Tabela de proporções final
# ══════════════════════════════════════════════════════════════════════════
props_all <- bind_rows(props_build, props_cov)

cat("\n══ RQ2 — Proporções por categoria e tendência ══\n")
print(props_all, n = Inf, width = Inf)

write_csv(props_all, OUT_PROPS)
cat(sprintf("\nTabela salva em %s\n", OUT_PROPS))


# ══════════════════════════════════════════════════════════════════════════
# Gráfico de barras: ML vs non-ML por tendência e tamanho
# ══════════════════════════════════════════════════════════════════════════
metric_label_map <- c(
  build_duration_median = "Duracao de build",
  test_coverage         = "Cobertura de testes (%)"
)

plot_bar <- props_all %>%
  filter(!is.na(size_category), size_category != "") %>%
  mutate(
    size_category = factor(size_category,
                           levels = c("small", "medium", "large"),
                           labels = c("Pequeno", "Medio", "Grande")),
    category  = factor(category, levels = c("ML", "non-ML")),
    trend     = factor(trend, levels = c("estável", "crescente", "decrescente")),
    metric_lbl = metric_label_map[metric]
  )

p_bar <- ggplot(plot_bar, aes(x = trend, y = prop_pct, fill = category)) +
  geom_col(position = position_dodge(width = 0.7), width = 0.6) +
  geom_text(aes(label = paste0(prop_pct, "%")),
            position = position_dodge(width = 0.7),
            vjust = -0.4, size = 2.8) +
  facet_grid(metric_lbl ~ size_category) +
  scale_fill_manual(values = c("ML" = "#4E79A7", "non-ML" = "#F28E2B")) +
  scale_y_continuous(limits = c(0, 110), breaks = c(0, 25, 50, 75, 100)) +
  labs(
    title = "RQ2 - Proporcao de projetos por tendencia: ML vs non-ML",
    x     = "Tendencia",
    y     = "Proporcao (%)",
    fill  = "Categoria"
  ) +
  theme_bw(base_size = 11) +
  theme(
    strip.background = element_rect(fill = "grey90"),
    legend.position  = "bottom",
    axis.text.x      = element_text(angle = 20, hjust = 1)
  )

ggsave(OUT_BARPLOT, p_bar, width = 10, height = 7)
cat(sprintf("Grafico de barras salvo em %s\n", OUT_BARPLOT))
