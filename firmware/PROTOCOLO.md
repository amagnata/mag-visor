# Protocolo USB do firmware MAG 4

Serial 8N1, começa em 921600 e muda com `N`. Sem pacotes por 3 s, volta a 921600.

PC para placa: `A7 5A`, tipo (1), número (1), tamanho (2, little-endian), dados, CRC-32 (4) de tipo até dados.
Placa para PC: `A7`, estado (1), número (1), tamanho (1), dados. Estados: `K` feito, `E` recusado, `N` CRC errado, `I` informação.
A placa tem quatro áreas de 12288 bytes, então o PC pode ter três imagens sem resposta.

| Tipo | Dados |
|---|---|
| `H` | Identificação, controladora, rotação, espaço para clipes e clipe tocando |
| `?` | Estatísticas: relógio, quadros exibidos, tempo de decodificação, erros |
| `J` | Quadro inteiro em JPEG 4:2:0 básico |
| `R`, `Z` | x, y, largura e altura (2 bytes cada) e pixels RGB565 big-endian, puros ou em zlib, até 5120 pixels |
| `O`, `I`, `L`, `C` | Rotação 0 a 3, inversão, brilho, LED RGB |
| `D`, `S` | Comportamento sem PC (modo e segundos), salvar ajustes |
| `N` | Nova velocidade (4 bytes) |
| `j`, `M` | Quadro JPEG de até 32 KB em partes: número da parte (1 byte, começa em 0) e dados. `M` é a última e mostra |
| `G` | Lista os clipes gravados, até 8, no formato de `B` |
| `B` | Começa a gravar um clipe: posição e tamanho (4 bytes cada, posição múltipla de 65536), rotação (1), identificação (16). Apaga os clipes que estiverem no lugar |
| `W` | Posição dentro do clipe (4 bytes) e dados. Pode repetir o último |
| `F` | Fim da gravação |
| `P` | Identificação (16 bytes) para tocar, ou vazio para parar |
| `V` | Paleta do que fica por cima do clipe: primeira entrada e, para cada cor, RGB565 (2 bytes) e opacidade de 0 a 32 |
| `Q` | Faixa de 16 linhas por cima do clipe: número da faixa e índices em zlib. Índice 0 é transparente. Sem dados, limpa a faixa. Faixa 255 limpa tudo |

Um clipe é uma sequência de quadros: tamanho (2 bytes), duração em milissegundos (2) e JPEG 4:2:0 básico do tamanho da tela. Se o desenho demora mais que a duração, a placa pula quadros.

Compilar: `pio run -d firmware`, ou `python build/firmware.py ili9341` com os pacotes oficiais do Arduino-ESP32 2.0.17.
