# Sal0 Voz

<img src="app/static/icon-512.png" width="112" alt="Ícone Sal0 Voz">

**Estúdio auto-hospedado de síntese de voz, clonagem, dublagem e legendagem.**

O Sal0 Voz organiza as etapas de criação de áudio com inteligência artificial em uma interface web. É possível transformar roteiros em fala, reutilizar referências vocais autorizadas, preparar personagens, dublar mídias e transcrever gravações. Projetos, referências, modelos, arquivos e resultados são administrados na própria instalação.

A solução oferece diferentes motores de síntese e clonagem, incluindo alternativas preparadas para CPU. O processamento em segundo plano utiliza filas persistentes e pontos de retomada, de modo que o navegador pode ser fechado durante a produção. A interface também pode ser acessada pelo cliente Android.

Os recursos disponíveis e os requisitos variam conforme o motor, idioma, referência e hardware. A qualidade da clonagem, a duração das pausas e a interpretação das emoções devem ser verificadas em cada resultado. Alguns modelos exigem licenças específicas, credenciais de download ou hardware com GPU.

## Para que serve

- **Converter texto em fala:** produzir locuções, materiais de estudo, narrativas e áudios personalizados.
- **Criar personagens e vozes reutilizáveis:** organizar gravações de referência, versões de personagens, idioma e parâmetros de geração.
- **Dublar áudios e vídeos:** transcrever a mídia original, adaptar falas aos tempos e criar uma nova versão com a voz selecionada.
- **Transcrever e legendar gravações:** disponibilizar texto e arquivos de legenda compatíveis com outros editores, incluindo SRT e VTT.
- **Experimentar estilos de interpretação:** selecionar expressividade e, quando o motor permitir, reações vocais ou instruções de estilo. O suporte varia entre modelos.
- **Gerenciar produções:** acompanhar fila, pausar, cancelar, retomar, organizar a Biblioteca e receber links dos resultados por Telegram.

Use referências vocais com consentimento e respeite as licenças dos modelos, a privacidade e os direitos das pessoas envolvidas. Não use a ferramenta para se passar por terceiros de maneira enganosa.


## Modelos e operação local

O Sal0 Voz prepara os pesos em segundo plano quando o contêiner inicia. Abra **Ajustes → Modelos** para acompanhar os downloads. A síntese usa a CPU e funciona sem rede depois da preparação.

| Perfil | Download aproximado | Quando usar |
|---|---:|---|
| MOSS-TTS Nano ONNX | 0,71 GiB | Padrão para texto e dublagem. Usa até 8 segundos de referência sem transcrição. |
| KittenTTS 2 C++ | 2,92 GiB | Interpretação e efeitos vocais. O motor usa pesos ternários e um decodificador local. |
| OmniVoice BR-PT 1.5 | 3,04 GiB | Português brasileiro. Ajuste experimental com 16 passos. |
| Pocket PT 6 camadas | 0,20 GiB | Português com clonagem leve, sem transcrição. Exige autorização do Hugging Face. |
| F5-TTS Brasil | 1,31 GiB | Português brasileiro com transcrição da referência e 16 passos em CPU. Uso não comercial. |
| Pocket PT 24 camadas | 0,63 GiB | Clonagem em português com o modelo maior. Exige autorização do Hugging Face. |

O Faster-Whisper large-v3-turbo continua responsável pela transcrição. Kitten, F5 e OmniVoice podem usar a transcrição fornecida pelo usuário ou preparar uma com o Whisper. Para comparar os seis, use uma gravação limpa de 6 a 8 segundos, de uma única pessoa.

Para liberar o Pocket, aceite os termos em [kyutai/pocket-tts](https://huggingface.co/kyutai/pocket-tts). Em **Ajustes → Modelos → Acesso ao Hugging Face**, salve um token de leitura autorizado. Os demais downloads seguem sem ele. Os seis perfis usam cerca de 8,8 GiB de armazenamento, além do Whisper, arquivos temporários e imagem.

Em **Texto em voz**, selecione **Prévia de até 5 s** para testar a primeira fala ou **Comparar modelos instalados** para ouvir a mesma frase nos modelos compatíveis. A fila mostra o tempo de síntese, velocidade relativa ao tempo real e RAM estimada. A medição inclui o carregamento inicial do motor. A prévia limita a reprodução a cinco segundos e o cálculo da velocidade considera a fala sintetizada antes do corte. O pico de memória soma amostras de RSS dos processos e pode contar páginas compartilhadas mais de uma vez.

O Compose limita o serviço a 3 CPUs e 12 GiB. A imagem também limita as bibliotecas de cálculo a três threads em instalações anteriores. O limite do Docker só muda quando o Compose atualizado é aplicado. A atualização preserva as mídias, vozes, projetos e pesos antigos em `/data`. Para gerar novamente um trabalho de um motor removido, abra o projeto, confira o novo perfil e envie outra tarefa.

A fila processa uma tarefa por vez. Falas longas são divididas de preferência na pontuação, com pontos de retomada. Se o motor de síntese ficar sem informar avanço durante 240 segundos, o processo é interrompido. Para alterar esse prazo, defina `SAL0_STALL_SECONDS` em segundos. Após três retomadas sem avanço a tarefa registra a falha. Se a memória inicial ficar insuficiente por três minutos, a fila pausa a tarefa para retomada manual.


A interface oferece os temas Cristal, Aurora, Wall e Tema antigo, com modos claro e escuro e controle de transparência. Consulte o [manual](MANUAL.md), a [documentação visual](APPEARANCE.md), a [validação](VALIDACAO.md) e os [avisos de terceiros](THIRD_PARTY_NOTICES.md).

## Reaproveitar uma criação

- **Voltar** e o botão de voltar do Android percorrem as telas abertas nesta sessão. No resultado, **Voltar à criação** abre o editor sem cancelar a tarefa.
- Em **Biblioteca → Projetos**, procure pelo nome ou por uma parte do roteiro. A busca ignora acentos e maiúsculas. **Abrir** edita o projeto salvo.
- Para reutilizar uma versão anterior, abra **Biblioteca → Resultados**. **Copiar texto** usa o roteiro daquela geração. **Editar cópia** permite alterar texto, voz ou modelo sem substituir o projeto. Em rede local HTTP, se a cópia automática falhar, o texto fica selecionado para copiar manualmente.
- Para comparar vozes, use **Outras vozes** em um resultado ou projeto. No editor, use **Gerar com outras vozes**. Selecione até 20 gravações. Cada uma recebe uma cópia do roteiro completo, inclusive quando a origem era uma prévia. Todas as falas e marcações de personagem usam a voz escolhida em cada cópia. A fila processa as versões uma por vez. Para aplicar a interpretação original de vários personagens, use **Editar cópia**.
- **Comparar modelos instalados** continua gerando prévias com uma mesma voz em motores diferentes.

## Instalar com Docker

1. Baixe [docker-compose.yml](docker-compose.yml) e ajuste as portas e a pasta de dados. Use Docker Compose, Portainer ou importe como aplicativo personalizado em uma plataforma compatível.
2. Confira a pasta de dados do host. Ela deve existir, ter permissões adequadas e espaço para as mídias e os modelos.
3. Inicie o aplicativo e abra `http://ENDERECO-DO-HOST:7886`. No próprio host, use `http://localhost:7886`.
4. Crie sua senha local.
5. Em **Criar → Texto em voz**, escolha ou envie a voz, escreva o novo texto e selecione o modelo.
6. Clique em **Gerar áudio**. O app prepara a referência automaticamente, usa o modelo escolhido e mostra o resultado na mesma tela.
7. Clique em **Adicionar outro** para reutilizar a voz salva. Para legendas, envie o áudio diretamente em **Criar → Legendar**.

Para iniciar pelo terminal no diretório do compose, execute:

```bash
docker compose pull
docker compose up -d
```

Preserve a pasta de dados e restrinja o acesso à instalação. A imagem usada pelo Compose é `ghcr.io/sal0-apps/sal0-voz:latest`. O workflow **CI e imagem Docker** verifica o código, a interface e a inicialização da imagem antes de publicar `latest`, a versão fixa `0.7.0` e o SHA do commit para rollback.


## O que está implementado

- Identidade Sal0, ícones SVG/PNG/ICO locais, tema claro/escuro e interface para computador/celular.
- Contas de usuários e administradores, sessões, proteção de origem e arquivos acessíveis somente após login.
- Configuração de Telegram por usuário para receber status e links para os resultados.
- Upload em Biblioteca → Arquivos e Biblioteca → Vozes; formatos de áudio/vídeo reconhecidos por FFmpeg são validados pelo conteúdo e convertidos automaticamente para a referência. Arquivos originais são preservados.
- Personagens com versões imutáveis; trabalhos preservam uma cópia do personagem usado.
- Editor com autosave, projetos e histórico de revisões.
- Roteiros com personagem, idioma, pausa, ritmo, volume e reações.
- Fila SQLite, um executor pesado por vez, pausa, cancelamento da árvore de processos e retomada automática após falta de RAM/interrupção, por checkpoint validado com SHA-256. Intervalo crescente entre tentativas; pausa e cancelamento manuais são respeitados.
- TTS de diagnóstico real em pt-BR/en-US com eSpeak NG.
- Adaptadores locais para os seis perfis de clonagem e Faster-Whisper em CPU INT8.
- Whisper encerra antes da clonagem; áudio longo e espectrograma usam disco com cálculo em blocos. Prompts completos de vozes persistem no trabalho, com apenas a voz atual em RAM. Montagem e envio ao Telegram também usam blocos.
- WAV, FLAC, MP3, Opus, SRT/VTT; legendas de TTS com tempos por trecho, sujeitas a revisão.
- Dublagem direta do vídeo, com transcrição Turbo automática e ajuste de ritmo para manter os tempos. SRT revisado continua opcional; nesse modo, excesso de duração acima de 10% exige revisão.
- Em Personalizar → Roteiro, as reações identificadas como vocalização são aproximações. O Kitten e o OmniVoice BR aceitam reações nativas específicas.
- Nome do áudio opcional; vazio gera nome da voz e número crescente.
- Cliente Android com configuração de rede, upload de áudio/vídeo e downloads: [APK](https://github.com/Sal0-Apps/Sal0-Voz/releases/tag/android-v0.5.3).
- Downloads dos modelos após iniciar o app, salvos no volume para reutilização; revisão fixa, licença, estimativa de tamanho e hashes. O navegador recebe apenas o status.
- Backup/restauração portável por CLI, inventário de hardware e healthcheck.

## Limites atuais e melhorias planejadas

- Benchmarks comparáveis de desempenho, memória e qualidade auditiva em diferentes CPUs, idiomas e referências de voz.
- Conversão direta de voz, tradução automática, separação/diarização, controle de emoções por instrução nos demais motores, avaliação auditiva das reações, voice design e treinamento.
- Alinhamento por palavra, editor gráfico de forma de onda, comparação de tomadas e testes extensivos de vídeo longo.
- Ampliação da validação em diferentes ambientes Docker e cenários de rede.

O app não troca um clone indisponível por uma voz pronta. O modo Trocar voz permanece identificado como pendente.

## Construir a imagem

```sh
docker compose -f compose.yaml build
docker compose -f compose.yaml up -d
```

Use `compose.yaml` para desenvolvimento/preparação, e `docker-compose.yml` para instalar a imagem publicada. Não monte a pasta do host sobre `/app`.

## Desenvolvimento e testes

Python 3.11/3.12, FFmpeg/FFprobe e eSpeak NG:

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 7886
```

Use apenas **um processo Uvicorn**. Os ambientes de IA ficam isolados em `/opt/engines` na imagem. O navegador não carrega os modelos.

[Manual completo](MANUAL.md) · [Guia original](Guia_Sal0_Voz_Local.md) · [Estado dos testes](VALIDACAO.md)
· [Mudanças e comparação com Karaokê](REVISAO_0_3_0.md)


Fala e reações usam a mesma voz congelada no trabalho. Os exemplos prontos e as antigas gravações por reação não são usados na geração. Arquivos enviados anteriormente permanecem na biblioteca e podem ser excluídos por seleção. Duração, intensidade e precisão das reações dependem do modelo; “vocalização” indica uma aproximação por sons escritos.

## Criação e limpeza em quatro passos

Em **Criar → Texto em voz**, escolha a voz, digite ou importe TXT/SRT como texto, escolha o modelo e gere o áudio. Em **Criar → Dublar**, escolha a voz, envie áudio ou vídeo, escolha o modelo e gere o vídeo dublado. O SRT e o ambiente separado ficam em Personalizar → Revisar falas ou adicionar ambiente, recolhidas por padrão. Um áudio gera MP4 com fundo simples; um vídeo mantém a imagem original.

Em **Biblioteca → Vozes / Arquivos / Resultados**, clique em **Selecionar** para marcar itens e excluir vários com uma confirmação. Resultados incluem arquivos e progresso de trabalhos pausados, cancelados e com falha. Arquivos usados por vozes ou trabalhos retomáveis ficam preservados e o app informa o motivo. Excluir uma voz preserva sua gravação e as vozes congeladas nos trabalhos enviados. Excluir resultados preserva o projeto e os originais.

A interface é servida pela instalação central e também é carregada pelo cliente Android compatível. Consulte as [versões publicadas](https://github.com/Sal0-Apps/Sal0-Voz/releases) e o [histórico de mudanças](RELEASE_NOTES.md).

A validação automatizada da imagem utiliza a voz de diagnóstico, sem baixar os pesos dos motores neurais. A qualidade e o desempenho dos modelos de IA precisam ser avaliados com mídias autorizadas na instalação de destino. Os downloads verificam os arquivos antes de disponibilizar os modelos.


## Telegram somente com links

Em **Ajustes → Telegram**, salve o bot, Chat ID e o **Endereço do aplicativo** que você abre no celular. A notificação contém um link para o andamento ou todos os resultados do trabalho; nenhum áudio, vídeo ou documento é anexado ou transferido ao Telegram. O link abre o app e exige o login normal. Para acesso remoto, use o endereço que já funciona pela sua rede/VPN. O endereço da página que enviou o trabalho é usado quando não houver outro configurado.

---

Parte da organização [Sal0 Apps](https://github.com/Sal0-Apps), dedicada a ferramentas auto-hospedadas de criação multimídia, automação e administração de serviços.
