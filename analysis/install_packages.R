# install_packages.R — Instala todos os pacotes necessários para a análise
# Execute uma vez antes de rodar rq1_analysis.R e rq2_analysis.R

# Biblioteca pessoal (evita necessidade de root no Manjaro/Arch)
user_lib <- Sys.getenv("R_LIBS_USER", unset = path.expand("~/R/library"))
if (!dir.exists(user_lib)) dir.create(user_lib, recursive = TRUE)
.libPaths(c(user_lib, .libPaths()))

pkgs <- c(
  "tidyverse",   # manipulação de dados e gráficos
  "effsize",     # cliff.delta()
  "dtwclust",    # clustering com Dynamic Time Warping
  "cluster",     # clusGap(), pam()
  "proxy",       # matriz de distâncias DTW
  "scales",      # formatação de eixos nos gráficos
  "patchwork"    # combinar múltiplos gráficos
)

to_install <- pkgs[!pkgs %in% installed.packages()[, "Package"]]
if (length(to_install) > 0) {
  install.packages(to_install, lib = user_lib, dependencies = TRUE,
                   repos = "https://cloud.r-project.org")
}
cat("Pacotes instalados com sucesso.\n")
