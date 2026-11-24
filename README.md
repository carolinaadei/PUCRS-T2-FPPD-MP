# T2 — Multiplicação de matrizes com MPI (Go + gompi)

Versão sequencial (fornecida) e versão paralela com MPI da multiplicação C = A × B, com N = 5000, medidas no cluster Atlântica.

## Estrutura

```
sequencial/    versão sequencial, como fornecida (main.go, go.mod, sequencial.job)
paralelo/      versão paralela (main.go, go.mod, go.sum)
jobs/          scripts sbatch: mm-<nós>x<processos por nó>.job, hello.job, lscpu.job
ferramentas/   gera_jobs.sh (gera os mm-*.job) e analisa.py (CSV, tabela e gráficos)
saidas/        todos os .out dos jobs, sem edição
dados/         execucoes.csv, processos.csv, resumo.csv e os gráficos
```

## Versão paralela

A matriz A é dividida em blocos de linhas, um por processo (o rank 0 também calcula a sua parte). B vai inteira para todos e cada bloco de C volta para o rank 0, que o recebe direto na posição certa. Quando N não é divisível pelo número de processos, as `N % p` linhas que sobram vão uma para cada um dos primeiros processos. As funções `geraMatrizes`, `multiplica` e `verifica` e a semente são cópias sem alteração da versão sequencial, então o bloco "Verificação" sai idêntico ao do sequencial.

```
mpirun -np P ./paralelo/paralelo [-n 5000] [-bcast linear|arvore]
```

- `-n`: dimensão das matrizes (padrão 5000, o valor das medições).
- `-bcast`: envio de B. `linear` = o rank 0 envia para cada processo, um de cada vez; `arvore` = árvore binomial, em ⌈log₂ p⌉ rodadas. O modo das medições oficiais está fixado em `ferramentas/gera_jobs.sh` e aparece na saída de cada execução.

O rank 0 imprime o tempo de cada fase (geração, distribuição, cálculo, coleta), o tempo total, uma linha `PROC` por processo e a verificação. O tempo total vai do `Barrier` inicial até o rank 0 receber o último bloco de C, ou seja, corresponde ao processo mais lento.

## Ambiente (cluster Atlântica)

Como na aula 19, com o `lad-go-mpi` (Go 1.23.2, OpenMPI 4.1.1):

```bash
git clone https://github.com/mvneves/lad-go-mpi.git ~/lad-go-mpi
cd ~/lad-go-mpi && source setup.sh && make     # define o PKG_CONFIG_PATH do OpenMPI e compila os exemplos
```

Em cada sessão nova, rodar `source ~/lad-go-mpi/setup.sh` antes de compilar.

## Compilação

No frontend, a partir da raiz do projeto:

```bash
(cd sequencial && go build -o sequencial .)
(cd paralelo && go build -o paralelo .)
```

## Teste de correção (antes de qualquer medição)

Numa alocação curta, com N pequeno:

```bash
salloc -N 1 -n 8
./sequencial/sequencial -n 500 | sed -n '/Verificação/,$p' > ref.txt
for p in 1 2 3 6 7 8; do
  for m in linear arvore; do
    mpirun -np $p ./paralelo/paralelo -n 500 -bcast $m | sed -n '/Verificação/,$p' | diff -q ref.txt - && echo "np=$p $m OK"
  done
done
exit
```

O bloco "Verificação" precisa sair idêntico ao do sequencial em todos os casos. Essas execuções são só de teste e não entram nos dados.

## Execução dos experimentos

Todas as medições usam N = 5000, 10 repetições por job e nó exclusivo. Submeter nesta ordem:

```bash
sbatch jobs/lscpu.job                     # hardware de um nó de computação (lscpu e free -h)
sbatch jobs/hello.job                     # 01-hello do lad-go-mpi em 2 nós
(cd sequencial && sbatch sequencial.job)  # referência do speedup; dá a duração de uma execução
sbatch jobs/mm-1x2.job                    # e assim por diante: um job por configuração
```

O `hello.job` procura o `lad-go-mpi` em `~/lad-go-mpi`; se estiver em outro lugar, usar `LAD=/caminho sbatch jobs/hello.job`.

| Série | Configurações (nós × processos por nó) |
|---|---|
| Referência | sequencial |
| Escalabilidade | 1x2, 1x4, 1x6, 1x8, 2x8, 4x8 |
| Rede | 1x8, 2x4, 4x2 |
| Processos por núcleo | 1x8, 1x16, 1x32 |

O 1x8 roda uma vez só e entra nas três séries. O limite é de 2 jobs na fila por usuário (`squeue -u $USER`). Até 8 processos por nó, cada processo fica preso a um núcleo físico (`--bind-to core`). O 1x16 usa Hyper-Threading (`--bind-to hwthread`) e o 1x32 usa `--oversubscribe`. Os jobs usam `--report-bindings`, então o `.out` mostra onde cada processo rodou.

Os `mm-*.job` são gerados por `ferramentas/gera_jobs.sh`, que também define o modo de envio de B. Para mudar algo, editar o gerador e rodar `./ferramentas/gera_jobs.sh` de novo, **antes** das medições oficiais.

Cada job grava `<nome>.<jobid>.out` no diretório de onde foi submetido. Ao terminar, mover todos para `saidas/` (`mkdir -p saidas && mv *.out sequencial/*.out saidas/`). **Os `.out` nunca são editados.** Se um job falhar, ressubmeter e guardar os dois arquivos.

## Análise

Requer Python 3.8+ e matplotlib:

```bash
python3 ferramentas/analisa.py saidas/ dados/
```

Gera em `dados/`:

- `execucoes.csv`: uma linha por execução;
- `processos.csv`: uma linha por processo de cada execução;
- `resumo.csv`: por configuração, mediana, mínimo e máximo do total, speedup, eficiência e mediana de cada fase;
- os gráficos `speedup.png`, `eficiencia.png`, `fases_rede.png` e `fases_ppn.png`.

O script avisa quando uma configuração não tem exatamente 10 repetições, quando um checksum difere do sequencial, quando alguma execução não usou N = 5000 e quando há mais de um modo de envio de B. Repetições incompletas (job interrompido) são descartadas e listadas.

Definições: speedup S(p) = mediana(T_seq) / mediana(T_par(p)); eficiência E(p) = S(p) / p; fração sequencial f = mediana(T_geração / T_total) do sequencial; Amdahl S(p) ≤ 1 / (f + (1 − f)/p), com teto 1/f.
