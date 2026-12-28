# MAG

Programa para Windows que mostra temperaturas, FPS do jogo, imagens, GIFs, relógio e música numa telinha ESP32 dentro do gabinete do PC, ligada por USB.

**[Site](https://amagnata.github.io/mag-visor/)** · **[Guia de uso](app/GUIA.md)** · **[Placa e pinos](PLACA.md)**

| | | |
|---|---|---|
| ![Painel](docs/img/painel.png) | ![GIF com dados](docs/img/gif-com-dados.png) | ![Anéis](docs/img/aneis.png) |
| ![Cyberpunk](docs/img/cyberpunk.png) | ![Música](docs/img/musica.png) | ![Relógio e clima](docs/img/relogio-e-clima.png) |

*Telas geradas pelo próprio programa, com valores de exemplo.*

## Placa usada

**ESP32-2432S028R**, conhecida como "Cheap Yellow Display" (CYD): ESP32, tela de 2,8 polegadas com 320 × 240, 4 MB de flash e conversor USB CH340.

A tela pode ter o controlador **ILI9341** ou **ST7789**. Há um firmware para cada um, e os dois vêm no programa. Os detalhes, os pinos e como descobrir qual é a sua estão em [PLACA.md](PLACA.md).

## Estado do projeto

O projeto está **em teste**, e o instalador ainda não foi publicado. Esta página acompanha a versão 2.1.0, que trabalha com imagens e GIFs.

| Item | Situação |
|---|---|
| Programa abrindo no Windows | Testado |
| Layouts e música | Testado no Windows |
| Windows reconhecendo a placa pela USB | Testado |
| Placa de verdade com tela ILI9341 | Funciona. Falta confirmar a imagem e os GIFs da 2.1.0 |
| Temperatura da GPU | Testada no Windows |
| Temperatura da CPU | Falta confirmar, depende do driver opcional PawnIO |
| Instalador | Falta confirmar em um Windows de verdade |
| Tela ST7789 | Falta confirmar. A placa testada usa ILI9341 |

Testou na sua? [Abra uma issue](https://github.com/amagnata/mag-visor/issues) contando o resultado e qual controlador de tela veio na placa.

## Como instalar

1. Quando sair, baixe o `MAG-Instalador.exe` em [Releases](https://github.com/amagnata/mag-visor/releases) (Windows 10 ou 11, 64 bits). Ele ainda não tem assinatura digital, então o Windows pode avisar que o programa é desconhecido. O SHA-256 vai estar na página da versão.
2. Ligue a placa com um cabo USB de dados. Se o Windows não reconhecer, instale o [driver CH340](https://www.wch-ic.com/downloads/CH341SER_EXE.html).
3. Em **Visor**, clique em **Instalar o firmware na placa**. O programa faz um backup completo antes.
4. Em **Layouts**, escolha a imagem.

A temperatura da CPU e da placa-mãe depende de uma opção do instalador que põe o driver [PawnIO](https://pawnio.eu). Alguns jogos com antitrapaça podem reclamar dele.

## Pastas

| Pasta | Conteúdo |
|---|---|
| `app/` | Programa em Python com PySide6 |
| `firmware/` | Firmware da placa, [protocolo USB](firmware/PROTOCOLO.md) e imagens prontas em `bin/` |
| `sensores/` | Leitor de temperaturas em C#, com LibreHardwareMonitor |
| `build/` | Montagem do firmware, da pasta do Windows e do instalador |
| `docs/` | Site |
| `licencas/` | Licenças dos componentes de outros autores |

Compilar o firmware com PlatformIO:

```
pio run -d firmware -e ili9341
pio run -d firmware -e st7789
```

`build/windows.py` monta o instalador no Linux com mingw-w64, Mono e NSIS.

## Licenças

O MAG é software livre sob a [GPL 3](LICENSE): você pode usar, estudar e modificar, e quem distribuir uma versão modificada precisa abrir o código também.

Os componentes de outros autores estão em [licencas/COMPONENTES.txt](licencas/COMPONENTES.txt). O clima usa o [Open-Meteo](https://open-meteo.com/).

## Privacidade e termos

O MAG não tem cadastro nem rastreamento, e os dados do PC vão só para a placa. A internet é usada para procurar versão nova no GitHub e, se você informar uma cidade, para o clima. Veja a [política de privacidade](https://amagnata.github.io/mag-visor/privacidade.html) e os [termos de uso](https://amagnata.github.io/mag-visor/termos.html).

As Issues são públicas. Não coloque nelas dados pessoais, senhas ou backups da placa.
