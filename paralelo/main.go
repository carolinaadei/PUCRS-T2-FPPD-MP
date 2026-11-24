// Multiplicação de matrizes: versão paralela com MPI (gompi).
//
// Uso: mpirun -np P ./paralelo [-n 5000] [-bcast linear|arvore]
//
// Divisão do trabalho: A em blocos de linhas (um bloco por processo, o rank 0
// inclusive), B inteira para todos, C devolvida por blocos de linhas ao rank 0.
// As funções geraMatrizes, multiplica e verifica são cópias SEM ALTERAÇÃO da
// versão sequencial.
package main

import (
	"flag"
	"fmt"
	"math/rand"
	"os"

	mpi "github.com/mvneves/gompi"
	"github.com/mvneves/gompi/comm"
)

// Semente fixa: as duas versões geram as mesmas matrizes.
const semente = 42

// Tags das mensagens.
const (
	tagA     = 0
	tagB     = 1
	tagC     = 2
	tagTempo = 3
	tagHost  = 4
)

// faixa devolve a primeira linha e o número de linhas do processo r entre p
// processos. As n%p linhas que sobram vão uma para cada um dos primeiros processos.
func faixa(r, p, n int) (ini, qtd int) {
	base, resto := n/p, n%p
	qtd = base
	if r < resto {
		qtd++
	}
	ini = r*base + min(r, resto)
	return
}

// bcastArvore envia buf do rank 0 para todos em árvore binomial:
// ceil(log2 p) rodadas em vez de p-1 envios sequenciais do rank 0.
func bcastArvore(world comm.Communicator, buf []float64, rank, size int) {
	mask := 1
	for mask < size {
		if rank&mask != 0 {
			world.Recv(buf, rank-mask, tagB)
			break
		}
		mask <<= 1
	}
	mask >>= 1
	for mask > 0 {
		if rank+mask < size {
			world.Send(buf, rank+mask, tagB)
		}
		mask >>= 1
	}
}

func main() {
	nFlag := flag.Int("n", 5000, "dimensão das matrizes")
	modo := flag.String("bcast", "linear", "envio de B: linear ou arvore")
	flag.Parse()
	n := *nFlag

	mpi.Init()
	defer mpi.Finalize()
	world := mpi.NewComm(true)
	rank, size := world.GetRank(), world.GetSize()
	host, _ := os.Hostname()

	if *modo != "linear" && *modo != "arvore" {
		if rank == 0 {
			fmt.Fprintf(os.Stderr, "erro: -bcast deve ser linear ou arvore (recebido %q)\n", *modo)
		}
		world.Abort("modo de envio de B inválido")
	}
	if size > n {
		if rank == 0 {
			fmt.Fprintf(os.Stderr, "erro: mais processos (%d) que linhas (%d)\n", size, n)
		}
		world.Abort("processos demais")
	}

	world.Barrier()
	t0 := mpi.WTime()

	// 1) Geração: só o rank 0.
	var A, B []float64
	if rank == 0 {
		A, B = geraMatrizes(n)
	}
	t1 := mpi.WTime()

	// 2) Distribuição: bloco de A para cada processo e B inteira para todos.
	ini, qtd := faixa(rank, size, n)
	var Aloc []float64
	if rank == 0 {
		for p := 1; p < size; p++ {
			pi, pq := faixa(p, size, n)
			world.Send(A[pi*n:(pi+pq)*n], p, tagA)
		}
		Aloc = A[ini*n : (ini+qtd)*n]
	} else {
		Aloc = make([]float64, qtd*n)
		world.Recv(Aloc, 0, tagA)
		B = make([]float64, n*n)
	}
	if *modo == "arvore" {
		bcastArvore(world, B, rank, size)
	} else if rank == 0 {
		for p := 1; p < size; p++ {
			world.Send(B, p, tagB)
		}
	} else {
		world.Recv(B, 0, tagB)
	}
	t2 := mpi.WTime()

	// 3) Cálculo: cada processo multiplica o seu bloco de linhas.
	Cloc := make([]float64, qtd*n)
	multiplica(Aloc, B, Cloc, n)
	t3 := mpi.WTime()

	// 4) Coleta: o rank 0 recebe cada bloco direto na posição certa de C.
	var C []float64
	if rank == 0 {
		C = make([]float64, n*n)
		copy(C[ini*n:], Cloc)
		for p := 1; p < size; p++ {
			pi, pq := faixa(p, size, n)
			world.Recv(C[pi*n:(pi+pq)*n], p, tagC)
		}
	} else {
		world.Send(Cloc, 0, tagC)
	}
	t4 := mpi.WTime()
	// Fim da janela medida. Daqui para baixo nada entra no tempo total.

	// Tempos de cada processo: distribuição (inclui a espera pela geração no
	// rank 0), cálculo, coleta e número de linhas.
	meus := []float64{t2 - t1, t3 - t2, t4 - t3, float64(qtd)}
	if rank == 0 {
		fmt.Printf("Paralelo: N=%d, processos=%d, bcast=%s, host rank 0=%s\n", n, size, *modo, host)
		fmt.Printf("Tempo de geração:       %.3f s\n", t1-t0)
		fmt.Printf("Tempo de distribuição:  %.3f s\n", t2-t1)
		fmt.Printf("Tempo de cálculo (r0):  %.3f s\n", t3-t2)
		fmt.Printf("Tempo de coleta:        %.3f s\n", t4-t3)
		fmt.Printf("Tempo total:            %.3f s\n", t4-t0)
		imprimeProc(0, host, meus)
		for p := 1; p < size; p++ {
			buf := make([]float64, 4)
			world.Recv(buf, p, tagTempo)
			var h string
			world.Recv(&h, p, tagHost)
			imprimeProc(p, h, buf)
		}
		verifica(C, n)
	} else {
		world.Send(meus, 0, tagTempo)
		world.Send(host, 0, tagHost)
	}
}

func imprimeProc(r int, h string, t []float64) {
	fmt.Printf("PROC rank=%d host=%s linhas=%d distribuicao=%.3f calculo=%.3f coleta=%.3f\n",
		r, h, int(t[3]), t[0], t[1], t[2])
}

// Funções da versão sequencial

// geraMatrizes devolve as matrizes A e B, de dimensão n×n, guardadas em
// slices unidimensionais linha a linha: o elemento [i][j] fica na posição i*n + j.
func geraMatrizes(n int) (A, B []float64) {
	rng := rand.New(rand.NewSource(semente))
	A = make([]float64, n*n)
	B = make([]float64, n*n)
	for i := range A {
		A[i] = rng.Float64()
	}
	for i := range B {
		B[i] = rng.Float64()
	}
	return A, B
}

// multiplica calcula C = A × B para um bloco de linhas de A.
// A e C têm o mesmo número de linhas (len(A)/n); B é a matriz n×n inteira.
//
// Os laços estão na ordem i-k-j: o laço interno percorre uma linha de B e
// uma linha de C, posições contíguas na memória, o que aproveita a cache.
func multiplica(A, B, C []float64, n int) {
	linhas := len(A) / n
	for i := 0; i < linhas; i++ {
		ci := C[i*n : (i+1)*n]
		for j := range ci {
			ci[j] = 0
		}
		for k := 0; k < n; k++ {
			a := A[i*n+k]
			bk := B[k*n : (k+1)*n]
			for j := range ci {
				ci[j] += a * bk[j]
			}
		}
	}
}

// verifica imprime os quatro cantos de C e a soma de todos os elementos.
// A saída deve ser idêntica nas versões sequencial e paralela.
func verifica(C []float64, n int) {
	fmt.Println("Verificação:")
	fmt.Printf("  C[0][0]     = %.15f\n", C[0])
	fmt.Printf("  C[0][N-1]   = %.15f\n", C[n-1])
	fmt.Printf("  C[N-1][0]   = %.15f\n", C[(n-1)*n])
	fmt.Printf("  C[N-1][N-1] = %.15f\n", C[(n-1)*n+n-1])
	soma := 0.0
	for _, v := range C {
		soma += v
	}
	fmt.Printf("  Checksum    = %.15f\n", soma)
}
