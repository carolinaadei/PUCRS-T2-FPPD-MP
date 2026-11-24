#!/bin/bash
# Gera um script sbatch por configuração (nós x processos por nó) na pasta jobs/
# da raiz do projeto, de onde quer que seja executado.
# Uso: ./ferramentas/gera_jobs.sh
BCAST=linear   # escolher linear ou arvore ANTES das medições oficiais e não mudar mais
cd "$(dirname "$0")/.." || exit 1
mkdir -p jobs
for cfg in 1x2 1x4 1x6 1x8 2x8 4x8 2x4 4x2 1x16 1x32; do
  nos=${cfg%x*}; ppn=${cfg#*x}; np=$((nos * ppn))
  if   [ "$ppn" -le 8 ];  then tasks=$ppn; map="--map-by ppr:${ppn}:node --bind-to core"
  elif [ "$ppn" -eq 16 ]; then tasks=16;   map="--use-hwthread-cpus --map-by ppr:16:node --bind-to hwthread"
  else                         tasks=16;   map="--oversubscribe --map-by ppr:${ppn}:node --bind-to none"
  fi
  cat > jobs/mm-${cfg}.job <<JOB
#!/bin/bash
#SBATCH -J mm-${cfg}
#SBATCH -N ${nos}
#SBATCH --ntasks-per-node=${tasks}
#SBATCH --exclusive
#SBATCH -t 01:00:00
#SBATCH -o %x.%j.out

# Configuração ${cfg}: ${nos} nó(s) x ${ppn} processos por nó = ${np} processos.
# Gerado por ferramentas/gera_jobs.sh (bcast=${BCAST}).
# Compilar antes, no frontend (cd paralelo && go build -o paralelo .), e submeter
# a partir da raiz do projeto com:
#   sbatch jobs/mm-${cfg}.job

if [ ! -x ./paralelo/paralelo ]; then
  echo "erro: ./paralelo/paralelo não encontrado; compile e submeta a partir da raiz do projeto" >&2
  exit 1
fi

echo "Início: \$(date)"
echo "Job:    \$SLURM_JOB_ID"
echo "Nós:    \$SLURM_JOB_NODELIST"
echo "Config: ${cfg}"

for r in \$(seq 1 10); do
  echo "== Repetição \$r"
  mpirun -np ${np} ${map} --report-bindings ./paralelo/paralelo -bcast ${BCAST}
done

echo "Fim:    \$(date)"
JOB
done
ls jobs
