# Protocolo USB do firmware MAG 3

Serial 8N1, começa em 921600 e muda com `N`. Sem pacotes por 3 s, volta a 921600.

PC para placa: `A7 5A`, tipo (1), número (1), tamanho (2, little-endian), dados, CRC-32 (4) de tipo até dados.
Placa para PC: `A7`, estado (1), número (1), tamanho (1), dados. Estados: `K` feito, `E` recusado, `N` CRC errado, `I` informação, `U` envie o clipe.
A placa tem quatro áreas de 12288 bytes, então o PC pode ter três imagens sem resposta.

| Tipo | Dados |
|---|---|
| `H` | Identificação, controladora, rotação e clipe gravado |
| `?` | Estatísticas: relógio, quadros exibidos, tempo de decodificação, erros |
| `J` | Quadro inteiro em JPEG 4:2:0 básico |
| `R`, `Z` | x, y, largura e altura (2 bytes cada) e pixels RGB565 big-endian, puros ou em zlib, até 5120 pixels |
| `O`, `I`, `L`, `C` | Rotação 0 a 3, inversão, brilho, LED RGB |
| `D`, `S` | Comportamento sem PC (modo e segundos), salvar ajustes |
| `N` | Nova velocidade (4 bytes) |
| `B`, `W`, `F`, `P` | Clipe: cabeçalho, dados, fim, tocar ou parar |

Compilar: `pio run -d firmware`, ou `python build/firmware.py ili9341` com os pacotes oficiais do Arduino-ESP32 2.0.17.
