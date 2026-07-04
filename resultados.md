# Resultados da Replicação — Bernardo et al. (2024)

## Contexto geral

- **Total de projetos analisados:** 349 (165 ML e 184 não-ML)
- **Estratificação por tamanho:**
  - Pequenos: ML = 19, não-ML = 78
  - Médios: ML = 77–78, não-ML = 75–77
  - Grandes: ML = 67–68, não-ML = 28–29
- **Período:** 2023–2025, sem restrição de nome de branch padrão
- **Métricas coletadas:** atividade de commits (proporção de dias com commit/mês), duração de build (segundos), tempo para correção de builds quebradas (horas), cobertura de testes (%)

---

## RQ1 — Em que medida as práticas de IC diferem entre projetos ML e não-ML?

**Método:** mediana por projeto → teste Mann-Whitney-Wilcoxon (α = 0,05) + Cliff's delta  
**Interpretação do Cliff's delta:** negligível < 0,147 | pequeno < 0,33 | médio < 0,474 | grande ≥ 0,474  
**Sinal do delta:** negativo = ML menor que não-ML | positivo = ML maior que não-ML

---

### Atividade de commits (dias com commit por mês)

> Mediana convertida de proporção para dias: valor × 31

| Tamanho | n ML | n nML | Mediana ML | Mediana nML | p-valor | Cliff's δ | Efeito | Significativo? |
|---------|------|-------|-----------|------------|---------|-----------|--------|----------------|
| Pequeno | 19 | 78 | 1,0 d | 4,6 d | 0,0143 | −0,361 | médio | ✅ sim |
| Médio | 78 | 77 | 2,6 d | 5,2 d | 0,0084 | −0,245 | pequeno | ✅ sim |
| Grande | 68 | 29 | 5,3 d | 13,7 d | 0,0322 | −0,276 | pequeno | ✅ sim |
| **Todos** | **165** | **184** | **3,1 d** | **6,0 d** | **0,0035** | **−0,180** | **pequeno** | ✅ **sim** |

**Interpretação:** projetos não-ML fazem commits em significativamente mais dias por mês do que projetos ML, em todos os tamanhos. A diferença é mais expressiva em projetos pequenos (efeito médio). Isso sugere que projetos ML concentram contribuições em períodos específicos, possivelmente associados a ciclos de treinamento e experimentação.

---

### Duração de build (segundos)

| Tamanho | n ML | n nML | Mediana ML | Mediana nML | p-valor | Cliff's δ | Efeito | Significativo? |
|---------|------|-------|-----------|------------|---------|-----------|--------|----------------|
| Pequeno | 19 | 78 | 249 s | 108 s | 0,0684 | +0,271 | pequeno | ❌ não |
| Médio | 77 | 77 | 351 s | 179 s | 0,0007 | +0,315 | pequeno | ✅ sim |
| Grande | 67 | 29 | 573 s | 308 s | 0,2850 | +0,138 | negligível | ❌ não |
| **Todos** | **163** | **184** | **399 s** | **177 s** | **< 0,001** | **+0,298** | **pequeno** | ✅ **sim** |

**Interpretação:** projetos ML demoram quase o dobro para buildar em comparação com não-ML (399 s vs 177 s, p < 0,001). A diferença é estatisticamente significativa no geral e em projetos médios. Em projetos pequenos e grandes a diferença não é significativa, possivelmente pelo menor número de projetos não-ML grandes (n = 29).

---

### Tempo para correção de builds quebradas (horas)

| Tamanho | n ML | n nML | Mediana ML | Mediana nML | p-valor | Cliff's δ | Efeito | Significativo? |
|---------|------|-------|-----------|------------|---------|-----------|--------|----------------|
| Pequeno | 19 | 75 | 0,17 h | 0,60 h | 0,1346 | −0,223 | pequeno | ❌ não |
| Médio | 77 | 75 | 0,37 h | 0,21 h | 0,0284 | +0,205 | pequeno | ✅ sim |
| Grande | 66 | 28 | 0,16 h | 0,22 h | 0,6509 | −0,059 | negligível | ❌ não |
| **Todos** | **162** | **178** | **0,32 h** | **0,30 h** | **0,6456** | **−0,029** | **negligível** | ❌ **não** |

**Interpretação:** no geral não há diferença significativa entre ML e não-ML. Apenas em projetos médios foi encontrada diferença (p = 0,028), onde ML corrige builds quebradas ligeiramente mais rápido do que não-ML.

---

### Cobertura de testes (%)

| Tamanho | n ML | n nML | Mediana ML | Mediana nML | p-valor | Cliff's δ | Efeito | Significativo? |
|---------|------|-------|-----------|------------|---------|-----------|--------|----------------|
| Pequeno | 7 | 20 | 78,1% | 88,0% | 0,8900 | −0,043 | negligível | ❌ não |
| Médio | 42 | 28 | 80,2% | 80,4% | 0,6660 | −0,062 | negligível | ❌ não |
| Grande | 25 | 9 | 78,3% | 55,0% | 0,3098 | +0,236 | pequeno | ❌ não |
| **Todos** | **74** | **57** | **78,6%** | **78,5%** | **0,8472** | **−0,020** | **negligível** | ❌ **não** |

**Interpretação:** nenhuma diferença significativa em qualquer tamanho. Ambas as categorias apresentam medianas em torno de 78–80%. Nota: cobertura disponível apenas para subconjunto dos projetos (131 de 349).

---

## RQ2 — Quais são as tendências de evolução da duração de build e cobertura de testes?

**Método:** séries temporais mensais → DTW clustering → clusgap (k ótimo) → classificação de tendência por regressão linear sobre o centroide  
**Tendências possíveis:** estável | crescente | decrescente  
**Projetos incluídos:** mínimo 6 meses de dados; clusters com n < 10 removidos do gráfico

---

### Duração de build — 323 projetos, k = 4 clusters

| Tamanho | Categoria | Estável | Decrescente | Crescente |
|---------|-----------|---------|-------------|-----------|
| Pequeno | ML | 94,1% (n=16) | 5,9% (n=1) | — |
| Pequeno | não-ML | 93,2% (n=69) | 6,8% (n=5) | — |
| Médio | ML | 94,2% (n=65) | 5,8% (n=4) | — |
| Médio | não-ML | 95,8% (n=69) | 4,2% (n=3) | — |
| Grande | ML | 90,5% (n=57) | 9,5% (n=6) | — |
| Grande | não-ML | 96,4% (n=27) | 3,6% (n=1) | — |

**Interpretação:** a esmagadora maioria dos projetos tem duração de build estável ao longo do tempo (90–97%), independentemente de ser ML ou não-ML. Uma pequena fração apresenta tendência decrescente (redução gradual da duração). Nenhum projeto apresentou tendência crescente. Não há diferença relevante entre ML e não-ML nos padrões de evolução.

---

### Cobertura de testes — 128 projetos, k = 4 clusters

| Tamanho | Categoria | Estável | Decrescente | Crescente |
|---------|-----------|---------|-------------|-----------|
| Pequeno | ML | 100% (n=7) | — | — |
| Pequeno | não-ML | 100% (n=19) | — | — |
| Médio | ML | 100% (n=41) | — | — |
| Médio | não-ML | 100% (n=28) | — | — |
| Grande | ML | 100% (n=25) | — | — |
| Grande | não-ML | 100% (n=8) | — | — |

**Interpretação:** 100% dos projetos com dados de cobertura apresentaram tendência estável, em todos os tamanhos e categorias. A cobertura de testes não evolui de forma significativa ao longo do ciclo de vida dos projetos analisados.

---

## O que escrever na Conclusão

### Resposta direta às RQs

**RQ1:** Projetos ML e não-ML diferem principalmente em **frequência de commits** (não-ML comita em mais dias, efeito pequeno a médio) e **duração de build** (ML builda ~2× mais devagar, efeito pequeno). Cobertura de testes e tempo para correção são semelhantes entre as categorias. Os resultados confirmam parcialmente Bernardo et al. (2024), que também identificaram builds mais longas em projetos ML, mas divergem quanto à cobertura de testes (o estudo original encontrou diferença em projetos médios; esta replicação não encontrou).

**RQ2:** Tanto projetos ML quanto não-ML mostram padrões **predominantemente estáveis** na duração de build (90–97%) e 100% estáveis na cobertura de testes. Não há diferença relevante entre as categorias na evolução temporal — nenhuma equipe está melhorando ou piorando essas métricas de forma consistente ao longo do tempo.

### Limitações a mencionar

1. **Validade externa:** amostra restrita a projetos open-source no GitHub com GitHub Actions — não generaliza para projetos proprietários ou outras plataformas de IC.
2. **Validade de construto:** cobertura de testes disponível apenas para 131 de 349 projetos (projetos com Coveralls ou CodeCov), o que pode introduzir viés de seleção.
3. **RQ2 — k_max:** o número máximo de clusters foi limitado a 4 para evitar agrupamentos espúrios (o protocolo original usa n−1), o que representa um desvio metodológico justificado.

---

## Figuras disponíveis

| Arquivo | Conteúdo |
|---------|----------|
| `output/rq1_boxplots.pdf` | Boxplots das 4 métricas por tamanho e categoria |
| `output/rq2_barplot.pdf` | Barras: proporção de tendências ML vs não-ML por tamanho |
| `output/rq2_centroids_build.pdf` | Centroides DTW da duração de build |
| `output/rq2_centroids_coverage.pdf` | Centroides DTW da cobertura de testes |
