# Como usar

1. **Primeira vez:** abra **Visor** e clique em **Instalar o firmware na placa**. O programa faz um backup completo antes. Feche o MAG antigo, porque os dois não podem usar a porta USB ao mesmo tempo.
2. **Escolher a imagem:** em **Layouts**, clique no que quiser. Os botões 0°, 90°, 180° e 270° giram a tela.
3. **Colocar foto ou GIF:** em **Imagem e GIF**, clique em **Escolher imagem ou GIF**. Vários arquivos tocam em sequência.
4. **Fechar a janela** não para o visor: o programa continua perto do relógio do Windows. Para encerrar, clique com o botão direito no ícone e escolha **Sair e parar o visor**.

# O que já existia no MAG antigo

- Uso de CPU, GPU, RAM e disco, relógio, texto e FPS do jogo
- GIF sozinho ou ao lado dos dados, ligado ou não à música, com ajuste de velocidade
- Editor com arrastar, camadas, cores, fontes e barras
- Vários layouts, com novo, duplicar e excluir
- Correção de cores invertidas e instalador da placa com backup

# O que é novo

**Programa**
- Instalador, funcionamento em segundo plano e abertura com o Windows
- Encontra a placa e reconecta sozinho
- Procura e baixa versões novas no GitHub. Você confirma a instalação em **Ajuda** ou no ícone perto do relógio
- Diagnóstico para copiar e colar numa mensagem
- Traz os layouts do MAG antigo

**Foto e GIF**
- PNG, JPG, BMP, GIF, WebP animado e APNG
- O GIF fica gravado na placa e toca de lá, sem depender do USB. A placa guarda vários GIFs
- Qualidade em primeiro lugar. O GIF toca na velocidade em que foi feito, até o limite da tela, perto de 30 quadros por segundo
- Dados do PC por cima do GIF, com transparência
- Vários arquivos em sequência, ajuste de velocidade, encaixe e escurecimento
- O último GIF pode continuar tocando com o programa fechado, se o USB tiver energia
- A aba mostra quantos quadros por segundo a placa está exibindo

**Sensores**
- Temperatura de CPU, GPU, ponto quente da GPU, disco, memória e placa-mãe
- Ventoinhas, consumo, clock, memória da GPU, leitura e gravação do disco
- Download e upload, bateria, processos e tempo ligado
- Qualquer outro sensor que aparecer na aba **Sensores**

**Visual**
- 16 layouts prontos, incluindo dois na vertical e quatro com GIF
- Anel, ponteiro, gráfico, barra e blocos
- Relógio analógico, data, clima, capa e nome da música, barras de áudio, imagens
- Fundo com cor, degradê, foto ou GIF, e transparência
- Fontes novas

**Tela**
- Girar em 0°, 90°, 180° e 270°
- Brilho, com horário noturno
- Teste de cores, troca de vermelho e azul, ajuste dos tons escuros e da saturação
- Luz traseira da placa conforme a temperatura

**Automático**
- Carrossel de layouts
- Layout próprio para jogo em tela cheia e para música
- Alerta quando a temperatura passa do limite que você escolher
- O que mostrar quando o PC desliga
- Importar e exportar layouts em um arquivo

# Se algo não funcionar

- **O visor não aparece:** use um cabo USB de dados e feche o MAG antigo. Se o Windows não reconhecer a placa, instale o [driver CH340](https://www.wch-ic.com/downloads/CH341SER_EXE.html).
- **A tela ficou branca depois de gravar:** em **Visor**, escolha a outra controladora e grave de novo.
- **Cores erradas ou lavadas:** em **Visor**, clique em **Testar as cores** e siga as opções.
- **Cadê o vídeo e o espelho do monitor:** saíram na versão 2.1.0, porque o USB da placa não leva vídeo com boa qualidade. Para usar um trecho de vídeo, transforme em GIF.
- **O GIF está com poucos quadros:** em **Visor**, instale o firmware novo. Sem ele, o PC precisa enviar cada quadro pelo USB. Veja também em quantos quadros o GIF foi feito, porque muitos têm só 10 por segundo.
- **O GIF fica parado com uma linha azul embaixo:** ele está sendo gravado na placa. Isso só acontece na primeira vez.
- **GIF muito comprido:** o que não cabe na memória da placa é enviado pelo USB, com menos quadros. Um GIF mais curto toca melhor.
- **A temperatura da CPU não aparece:** rode o instalador de novo com a opção **Temperatura da CPU e da placa-mãe** marcada. Alguns jogos com antitrapaça podem reclamar do driver PawnIO, que faz essa leitura. Ele pode ser removido em Aplicativos do Windows.
- **Voltar ao MAG antigo:** em **Visor**, clique em **Voltar um backup** e escolha o arquivo. A pasta do MAG antigo continua funcionando.

# Seus dados

- O programa guarda as configurações em `%LOCALAPPDATA%\MAG`. As fotos e os GIFs originais não são copiados, então mantenha os arquivos no lugar.
- Ao desinstalar, o MAG pergunta se você quer apagar as configurações. Os backups da placa e os dados do MAG antigo ficam na pasta de qualquer forma.
- O MAG usa a internet para procurar versão nova no GitHub e, se você informar uma cidade, para buscar o clima no [Open-Meteo](https://open-meteo.com/).
- Leia a [política de privacidade](https://amagnata.github.io/mag-visor/privacidade.html) e os [termos de uso](https://amagnata.github.io/mag-visor/termos.html).
