#!/usr/bin/env Rscript
# Oráculo de referencia en R (VER-01 §3.2) para validar wilson_ci, empirical_bayes,
# moran_global y lisa_local sobre los fixtures de GeoQuipu.
# Uso: Rscript tests/golden/generate.R

suppressPackageStartupMessages({
  library(arrow)
  library(jsonlite)
  library(spdep)
})

fixtures_dir <- "tests/fixtures"
golden_dir <- "tests/golden"
dir.create(golden_dir, showWarnings = FALSE, recursive = TRUE)

# 1. Wilson CI (95%, sin corrección de continuidad de Yates)
wilson_cases <- data.frame(
  id = c("caso_pequeno", "caso_mediano", "caso_grande", "caso_cero", "caso_completo"),
  num = c(5, 18, 420, 0, 50),
  den = c(20, 50, 1000, 40, 50),
  stringsAsFactors = FALSE
)

wilson_out <- lapply(seq_len(nrow(wilson_cases)), function(i) {
  row <- wilson_cases[i, ]
  pt <- prop.test(row$num, row$den, conf.level = 0.95, correct = FALSE)
  list(
    id = row$id,
    num = row$num,
    den = row$den,
    estimate = as.numeric(pt$estimate),
    ci_low = as.numeric(pt$conf.int[1]),
    ci_high = as.numeric(pt$conf.int[2])
  )
})
write_json(wilson_out, file.path(golden_dir, "wilson_golden.json"), auto_unbox = TRUE, digits = 12)

# 2. Bayes Empírico global de Marshall (spdep::EBest) sobre Moquegua + Cusco 2017
df <- as.data.frame(read_parquet(file.path(fixtures_dir, "moq_cusco_distritos_2017.parquet")))
eb_global <- EBest(df$hogares, df$pob_censada, family = "poisson")
eb_out <- list(
  dataset_id = "censo_2017",
  scope = "moquegua_cusco",
  n_units = nrow(df),
  prior_mean = sum(df$hogares) / sum(df$pob_censada),
  rows = lapply(seq_len(nrow(df)), function(i) {
    list(
      geo_id = as.character(df$geo_id[i]),
      raw_rate = eb_global$raw[i],
      eb_rate = eb_global$estmm[i]
    )
  })
)
write_json(eb_out, file.path(golden_dir, "empirical_bayes_golden.json"), auto_unbox = TRUE, digits = 12)

# 3. I de Moran global y LISA local con FDR (BH) sobre Moquegua + Cusco 2017
nb <- read.gal(file.path(fixtures_dir, "moq_cusco_distrito_queen.gal"), override.id = TRUE)
lw <- nb2listw(nb, style = "W", zero.policy = TRUE)
rate <- df$hogares / df$pob_censada

set.seed(42)
mc <- moran.mc(rate, lw, nsim = 999, zero.policy = TRUE)
set.seed(42)
lisa <- localmoran_perm(rate, lw, nsim = 999, zero.policy = TRUE)
q_bh <- p.adjust(lisa[, "Pr(folded) Sim"], method = "BH")

moran_out <- list(
  dataset_id = "censo_2017",
  scope = "moquegua_cusco",
  n_units = nrow(df),
  moran_i = as.numeric(mc$statistic),
  p_sim = as.numeric(mc$p.value),
  lisa_p_bh = as.numeric(q_bh)
)
write_json(moran_out, file.path(golden_dir, "moran_lisa_golden.json"), auto_unbox = TRUE, digits = 12)

# 4. Encuesta compleja ENAHO (survey::svydesign)
if (requireNamespace("survey", quietly = TRUE)) {
  library(survey)
  svy_golden <- fromJSON(file.path(golden_dir, "survey_enaho_golden.json"))
  svy_df <- as.data.frame(svy_golden$rows)
  options(survey.lonely.psu = "adjust")
  des <- svydesign(ids = ~conglome, strata = ~estrato, weights = ~factor07, data = svy_df, nest = TRUE)
  print(svyby(~ingreso, ~geo_id, des, svymean))
  print(svyby(~pobre, ~geo_id, des, svymean))
  print(svyby(~ingreso, ~geo_id, des, svytotal))
  print(svyby(~ingreso, ~geo_id, des, svyratio, denominator = ~miembros))
}
