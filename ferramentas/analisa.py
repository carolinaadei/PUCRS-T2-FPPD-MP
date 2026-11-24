#!/usr/bin/env python3
"""Lê os arquivos .out dos jobs e gera o CSV, a tabela-resumo e os gráficos.

Uso: python3 analisa.py <pasta_com_os_.out> [<pasta_de_saida>]

Gera, na pasta de saída (padrão: dados/):
  execucoes.csv   uma linha por execução (configuração, repetição, job, tempos por fase)
  processos.csv   uma linha por processo por execução (para a pergunta 5)
  resumo.csv      por configuração: mediana/mín/máx do total, speedup, eficiência
  speedup.png, eficiencia.png, fases_rede.png, fases_ppn.png

Avisa quando uma configuração tem menos (ou mais) de 10 repetições, quando um
checksum difere do sequencial, quando alguma execução não usou N = 5000 e quando
há mais de um modo de envio de B (-bcast) entre as execuções paralelas.
Repetições incompletas (job que caiu no meio) são descartadas e listadas.
"""
import csv
import re
import statistics as st
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402

N_OFICIAL = 5000
REPETICOES = 10
ESCALABILIDADE = ["1x2", "1x4", "1x6", "1x8", "2x8", "4x8"]
REDE = ["1x8", "2x4", "4x2"]
PPN = ["1x8", "1x16", "1x32"]

CORES = {"ger": "#2a78d6", "dist": "#eb6834", "calc": "#1baf7a", "coleta": "#eda100"}
TINTA = "#3d3d3a"
GRADE = "#e3e2dc"

RE_TEMPO = re.compile(r"^Tempo (?:de )?(geração|distribuição|cálculo \(r0\)|multiplicação|coleta|total)\s*:\s*([\d.]+) s")
RE_PROC = re.compile(r"^PROC rank=(\d+) host=(\S+) linhas=(\d+) distribuicao=([\d.]+) calculo=([\d.]+) coleta=([\d.]+)")
RE_CHECK = re.compile(r"^\s*Checksum\s*=\s*(\S+)")
RE_CABECALHO = re.compile(r"^(Sequencial|Paralelo): N=(\d+)")
RE_BCAST = re.compile(r"bcast=(\w+)")
CHAVE = {"geração": "geracao", "distribuição": "distribuicao", "cálculo (r0)": "calculo_r0",
         "multiplicação": "calculo_r0", "coleta": "coleta", "total": "total"}


def le_arquivo(caminho):
    """Devolve (lista de execuções, lista de processos) de um arquivo .out."""
    execs, procs = [], []
    job, config, atual = None, None, None
    for linha in caminho.read_text(encoding="utf-8", errors="replace").splitlines():
        if linha.startswith("Job:"):
            job = linha.split(":", 1)[1].strip()
        elif linha.startswith("Config:"):
            config = linha.split(":", 1)[1].strip()
        elif linha.startswith("== Repetição"):
            atual = {"arquivo": caminho.name, "job": job, "config": config or "seq",
                     "repeticao": int(linha.split()[-1])}
            execs.append(atual)
        elif atual is None:
            continue
        elif m := RE_CABECALHO.match(linha):
            atual["n"] = int(m.group(2))
            b = RE_BCAST.search(linha)
            atual["bcast"] = b.group(1) if b else "-"
        elif m := RE_TEMPO.match(linha):
            atual[CHAVE[m.group(1)]] = float(m.group(2))
        elif m := RE_PROC.match(linha):
            procs.append({"arquivo": caminho.name, "job": job, "config": atual["config"],
                          "repeticao": atual["repeticao"], "rank": int(m.group(1)),
                          "host": m.group(2), "linhas": int(m.group(3)),
                          "distribuicao": float(m.group(4)), "calculo": float(m.group(5)),
                          "coleta": float(m.group(6))})
        elif m := RE_CHECK.match(linha):
            atual["checksum"] = m.group(1)
    return execs, procs


def nprocs(cfg):
    if cfg == "seq":
        return 1
    a, b = cfg.split("x")
    return int(a) * int(b)


def eixo_limpo(ax):
    for lado in ("top", "right"):
        ax.spines[lado].set_visible(False)
    for lado in ("left", "bottom"):
        ax.spines[lado].set_color(GRADE)
    ax.tick_params(colors=TINTA, labelsize=9)
    ax.grid(True, color=GRADE, linewidth=0.6)
    ax.set_axisbelow(True)


def main():
    # Acentos corretos também no Windows, quando a saída vai para um pipe ou arquivo.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    entrada = Path(sys.argv[1])
    saida = Path(sys.argv[2] if len(sys.argv) > 2 else "dados")
    saida.mkdir(parents=True, exist_ok=True)

    execs, procs = [], []
    for arq in sorted(entrada.glob("*.out")):
        e, p = le_arquivo(arq)
        execs += e
        procs += p

    # Repetição sem tempo total ou sem checksum = job que caiu no meio: fica de fora.
    incompletas = [e for e in execs if "total" not in e or "checksum" not in e]
    execs = [e for e in execs if "total" in e and "checksum" in e]
    validas = {(e["arquivo"], e["repeticao"]) for e in execs}
    procs = [p for p in procs if (p["arquivo"], p["repeticao"]) in validas]
    for e in incompletas:
        print(f"AVISO: repetição {e['repeticao']} de {e['arquivo']} está incompleta e foi descartada")

    # calculo_max / calculo_min entre os processos de cada execução
    por_exec = {}
    for p in procs:
        por_exec.setdefault((p["arquivo"], p["repeticao"]), []).append(p["calculo"])
    for e in execs:
        calc = por_exec.get((e["arquivo"], e["repeticao"]), [e.get("calculo_r0", 0.0)])
        e["calculo_max"], e["calculo_min"] = max(calc), min(calc)
        e["processos"] = nprocs(e["config"])

    campos = ["config", "processos", "repeticao", "job", "arquivo", "n", "bcast", "geracao",
              "distribuicao", "calculo_r0", "calculo_max", "calculo_min", "coleta", "total", "checksum"]
    with open(saida / "execucoes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(execs)
    with open(saida / "processos.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["config", "repeticao", "job", "arquivo", "rank", "host",
                                          "linhas", "distribuicao", "calculo", "coleta"])
        w.writeheader()
        w.writerows(procs)

    fora = sorted({(e["arquivo"], e.get("n")) for e in execs if e.get("n") != N_OFICIAL})
    for arq, n in fora:
        print(f"AVISO: {arq} tem execuções com N={n} (as medições oficiais usam N={N_OFICIAL})")
    modos = sorted({e["bcast"] for e in execs if e["config"] != "seq" and "bcast" in e})
    if len(modos) > 1:
        print(f"AVISO: há execuções com modos de envio de B diferentes: {', '.join(modos)}")

    grupos = {}
    for e in execs:
        grupos.setdefault(e["config"], []).append(e)
    if "seq" not in grupos:
        sys.exit("faltam as saídas do sequencial (o .out do sequencial.job)")

    seq = grupos["seq"]
    t_seq = st.median(e["total"] for e in seq)
    f_serial = st.median(e["geracao"] / e["total"] for e in seq)
    check_ref = seq[0]["checksum"]

    resumo = {}
    for cfg, lista in grupos.items():
        tot = [e["total"] for e in lista]
        p = nprocs(cfg)
        med = {k: st.median(e.get(k, 0.0) for e in lista)
               for k in ("geracao", "distribuicao", "calculo_r0", "calculo_max", "coleta")}
        s = t_seq / st.median(tot)
        resumo[cfg] = {"config": cfg, "processos": p, "repeticoes": len(lista),
                       "total_mediana": st.median(tot), "total_min": min(tot), "total_max": max(tot),
                       "speedup": s, "eficiencia": s / p, **{k + "_mediana": v for k, v in med.items()},
                       "checksum_ok": all(e["checksum"] == check_ref for e in lista)}
    ordem = ["seq"] + sorted((c for c in resumo if c != "seq"), key=lambda c: (nprocs(c), c))
    with open(saida / "resumo.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(resumo["seq"].keys()))
        w.writeheader()
        for c in ordem:
            w.writerow(resumo[c])

    print(f"Execuções lidas: {len(execs)} | T_seq (mediana) = {t_seq:.3f} s")
    print(f"Fração sequencial f = {f_serial:.5f} -> teto de Amdahl 1/f = {1 / f_serial:.1f}")
    for c in ordem:
        r = resumo[c]
        aviso = ""
        if r["repeticoes"] < REPETICOES:
            aviso += f"  <-- MENOS DE {REPETICOES} REPETIÇÕES"
        elif r["repeticoes"] > REPETICOES:
            aviso += f"  <-- MAIS DE {REPETICOES} REPETIÇÕES (ressubmissão? confira os arquivos)"
        aviso += "" if r["checksum_ok"] else "  <-- CHECKSUM DIFERENTE DO SEQUENCIAL"
        print(f"{c:>5} p={r['processos']:>2} total={r['total_mediana']:.3f}s "
              f"[{r['total_min']:.3f}-{r['total_max']:.3f}] S={r['speedup']:.2f} E={r['eficiencia']:.2f}{aviso}")

    # Speedup (log-log) com ideal e Amdahl
    esc = [c for c in ESCALABILIDADE if c in resumo]
    if esc:
        ps = [nprocs(c) for c in esc]
        rotulo = matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}")
        fig, ax = plt.subplots(figsize=(6, 4.2))
        eixo_limpo(ax)
        pmax = max(ps) * 1.4
        xs = [2 ** (i / 20) for i in range(0, int(20 * (len(bin(int(pmax))) - 2)) + 1) if 2 ** (i / 20) <= pmax]
        ax.plot(xs, xs, color="#8a8984", linewidth=1.2, linestyle="--", label="Ideal (S = p)")
        ax.plot(xs, [1 / (f_serial + (1 - f_serial) / x) for x in xs], color=CORES["dist"],
                linewidth=1.5, label=f"Amdahl (f = {f_serial:.4f})")
        ax.axhline(1 / f_serial, color=CORES["dist"], linewidth=0.8, linestyle=":",
                   label=f"Teto de Amdahl (1/f = {1 / f_serial:.0f})")
        ax.plot(ps, [resumo[c]["speedup"] for c in esc], color=CORES["ger"], linewidth=2,
                marker="o", markersize=7, label="Medido (mediana)")
        for c, p in zip(esc, ps):
            ax.annotate(c, (p, resumo[c]["speedup"]), textcoords="offset points", xytext=(6, -12),
                        fontsize=8, color=TINTA)
        ax.set_xscale("log", base=2)
        ax.set_yscale("log", base=2)
        for eixo in (ax.xaxis, ax.yaxis):
            eixo.set_major_formatter(rotulo)
            eixo.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.set_xlabel("Processos", color=TINTA)
        ax.set_ylabel("Speedup", color=TINTA)
        ax.set_title("Speedup: série de escalabilidade", color=TINTA, fontsize=11, loc="left")
        ax.legend(frameon=False, fontsize=8)
        fig.tight_layout()
        fig.savefig(saida / "speedup.png", dpi=200)
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(6, 3.6))
        eixo_limpo(ax)
        ax.plot(ps, [resumo[c]["eficiencia"] for c in esc], color=CORES["ger"], linewidth=2,
                marker="o", markersize=7, label="Medida (mediana)")
        ax.axhline(1, color="#8a8984", linewidth=1.2, linestyle="--", label="Ideal")
        ax.set_xscale("log", base=2)
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.set_xticks(ps)
        ax.set_xticklabels([f"{c}\n(p={p})" for c, p in zip(esc, ps)])
        ax.set_ylim(0, 1.1)
        ax.set_ylabel("Eficiência (S / p)", color=TINTA)
        ax.set_title("Eficiência: série de escalabilidade", color=TINTA, fontsize=11, loc="left")
        ax.legend(frameon=False, fontsize=8)
        fig.tight_layout()
        fig.savefig(saida / "eficiencia.png", dpi=200)
        plt.close(fig)

    # Tempo por fase (barras empilhadas, rank 0): rede e processos por núcleo
    for nome, serie, titulo in (("fases_rede", REDE, "Tempo por fase: série de rede (8 processos)"),
                                ("fases_ppn", PPN, "Tempo por fase: processos por núcleo (1 nó)")):
        cfgs = [c for c in serie if c in resumo]
        if not cfgs:
            continue
        fig, ax = plt.subplots(figsize=(6, 3.8))
        eixo_limpo(ax)
        ax.grid(axis="x", visible=False)
        base = [0.0] * len(cfgs)
        for chave, rotulo in (("geracao", "Geração"), ("distribuicao", "Distribuição"),
                              ("calculo_r0", "Cálculo (rank 0)"), ("coleta", "Coleta")):
            vals = [resumo[c][chave + "_mediana"] for c in cfgs]
            cor = CORES[{"geracao": "ger", "distribuicao": "dist", "calculo_r0": "calc", "coleta": "coleta"}[chave]]
            ax.bar(cfgs, vals, bottom=base, width=0.55, color=cor, edgecolor="white", linewidth=1.5, label=rotulo)
            base = [b + v for b, v in zip(base, vals)]
        for i, c in enumerate(cfgs):
            ax.text(i, base[i], f"{base[i]:.2f} s", ha="center", va="bottom", fontsize=8, color=TINTA)
        ax.set_ylim(0, max(base) * 1.12)  # espaço para o rótulo do total acima da barra mais alta
        ax.set_ylabel("Tempo (s, mediana)", color=TINTA)
        ax.set_title(titulo, color=TINTA, fontsize=11, loc="left")
        ax.legend(frameon=False, fontsize=8, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.1))
        fig.tight_layout()
        fig.savefig(saida / f"{nome}.png", dpi=200)
        plt.close(fig)


if __name__ == "__main__":
    main()
