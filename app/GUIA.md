# Como usar

1. **Primeira vez:** abra **Visor** e clique em **Instalar o firmware na placa**. O programa faz um backup completo antes. Feche o MAG antigo, porque os dois não podem usar a porta USB ao mesmo tempo.
2. **Escolher a imagem:** em **Layouts**, clique no que quiser. Os botões 0°, 90°, 180° e 270° giram a tela.
3. **Colocar vídeo:** em **Vídeo**, clique em **Escolher vídeos**. Vários vídeos tocam em sequência.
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

**Vídeo**
- MP4, MKV, AVI, MOV, WEBM, GIF e outros, de qualquer duração
- Lista de vídeos em sequência e dados por cima do vídeo
- Espelho do monitor, na tela inteira ou aproximado de 2 a 6 vezes, seguindo o mouse
- Clipe gravado na placa, que toca com o programa fechado
- Teste que mostra quantos quadros por segundo a sua placa exibiu

**Sensores**
- Temperatura de CPU, GPU, ponto quente da GPU, disco, memória e placa-mãe
- Ventoinhas, consumo, clock, memória da GPU, leitura e gravação do disco
- Download e upload, bateria, processos e tempo ligado
- Qualquer outro sensor que aparecer na aba **Sensores**

**Visual**
- 16 layouts prontos, incluindo dois na vertical
- Anel, ponteiro, gráfico, barra e blocos
- Relógio analógico, data, clima, capa e nome da música, barras de áudio, imagens
- Fundo com cor, degradê, imagem ou vídeo, e transparência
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
- **Imagem em blocos:** atualize para a versão 2.0.3 ou mais nova e instale o firmware novo. Se continuar, clique em **Copiar diagnóstico** em **Visor** e mande o texto.
- **O vídeo está abaixo de 30:** em **Visor**, veja se há um firmware mais novo e instale. Os firmwares 1 e 2 atrasam o vídeo. Depois ligue a placa direto numa porta do PC, sem hub, e repita o teste em **Vídeo**.
- **A temperatura da CPU não aparece:** rode o instalador de novo com a opção **Temperatura da CPU e da placa-mãe** marcada. Alguns jogos com antitrapaça podem reclamar do driver PawnIO, que faz essa leitura. Ele pode ser removido em Aplicativos do Windows.
- **Voltar ao MAG antigo:** em **Visor**, clique em **Voltar um backup** e escolha o arquivo. A pasta do MAG antigo continua funcionando.

O programa guarda as configurações em `%LOCALAPPDATA%\MAG`. Os vídeos não são copiados, então mantenha os arquivos no lugar.
