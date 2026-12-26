# Placa ESP32-2432S028R

Também vendida como "Cheap Yellow Display" ou CYD. Confira o código **ESP32-2432S028R** no anúncio e no verso da placa. Modelos parecidos, de outro tamanho ou com outro código, não funcionam com este firmware.

| Item | Valor |
|---|---|
| Processador | ESP32, dois núcleos, 240 MHz |
| Flash | 4 MB |
| Tela | 2,8 polegadas, 320 × 240 |
| Controlador da tela | ILI9341 ou ST7789 |
| Toque | Resistivo, XPT2046 (o MAG não usa) |
| USB | Conversor CH340 |

## Onde comprar

**Escolha a tela de 2,8 polegadas.** O anúncio vende a placa em mais de um tamanho, e o MAG só funciona na de 2,8" (320 × 240), modelo ESP32-2432S028R.

- [Já está no Brasil, na Shopee](https://s.shopee.com.br/9ARHFiWYSf): chega mais rápido, custa mais.
- [Importada, na Shopee](https://s.shopee.com.br/4VfRhHttf3): mais barata, demora mais para chegar.

*Links de afiliado: se você comprar por eles, o autor do MAG pode receber uma comissão.*

## Qual firmware usar

| Controlador | Arquivo | Ambiente no PlatformIO |
|---|---|---|
| ILI9341 | `firmware/bin/mag-ili9341.bin` | `ili9341` |
| ST7789 | `firmware/bin/mag-st7789.bin` | `st7789` |

O programa tenta reconhecer a tela pelo firmware antigo do MAG. Se não conseguir, usa ILI9341. Se a tela ficar branca, escolha a outra opção em **Visor** e grave de novo. Se as cores saírem em negativo, mude **Corrigir cores invertidas**.

Há placas com uma porta micro USB e outras com micro USB e USB-C. Na porta USB-C, o cabo USB-C dos dois lados costuma não funcionar. Use um cabo USB-A para USB-C.

## Pinos que o MAG usa

| Função | GPIO |
|---|---|
| Tela MOSI | 13 |
| Tela SCLK | 14 |
| Tela CS | 15 |
| Tela DC | 2 |
| Tela RST | 12 |
| Luz da tela | 21 |
| LED vermelho | 4 (liga em nível baixo) |
| LED verde | 16 (liga em nível baixo) |
| LED azul | 17 (liga em nível baixo) |
| Serial USB | 1 (TX) e 3 (RX) |

A tela usa o barramento HSPI a 40 MHz na inicialização.

## Pinos da placa que o MAG não usa

| Função | GPIO |
|---|---|
| Toque CLK, MOSI, MISO | 25, 32, 39 |
| Toque CS, IRQ | 33, 36 |
| Cartão SD CS, SCK, MISO, MOSI | 5, 18, 19, 23 |
| Alto-falante | 26 |
| Sensor de luz | 34 |
| Livres nos conectores | 22, 27 e 35 (35 só entrada) |
| Botão BOOT | 0 |

## Memória

| Área | Início | Tamanho |
|---|---|---|
| Programa | `0x10000` | 1 MB |
| Clipe gravado | `0x110000` | 2,875 MB |

As imagens em `firmware/bin` são completas e vão no endereço `0x0`:

```
esptool --chip esp32 --port COM4 write_flash 0x0 firmware/bin/mag-ili9341.bin
```

Troque `COM4` pela porta da sua placa. Isso apaga o que havia nela. O programa faz um backup antes; pelo comando, não.

Referência da pinagem geral: [ESP32-Cheap-Yellow-Display](https://github.com/witnessmenow/ESP32-Cheap-Yellow-Display).
