# Manual do Sal0 Voz 0.7.0

## Primeira instalação

O Compose do ZimaOS publica a porta **7886**, preservando a porta 7885 do Karaoke. Confirme o disco antes de usar o caminho `/DATA/AppData/sal0-voz`. Os dados, contas, configurações do Telegram e todos os modelos preparados ficam nesse volume; recriar o container mantendo o volume preserva esses arquivos.

O entrypoint prepara a pasta e inicia o serviço como usuário não privilegiado (UID 1000). Se restaurar arquivos com outro proprietário, ajuste as permissões do diretório de dados no servidor. Não use container privilegiado.

## Modelos e recursos em CPU

Quando uma referência causa instabilidade numérica no Kitten, a geração tenta uma vez sem o trecho de contexto da gravação. O perfil da voz e a referência do decodificador continuam ativos, mas a entonação pode mudar.

O Sal0 Voz prepara os pesos em segundo plano quando o contêiner inicia. Abra **Ajustes → Modelos** para acompanhar os downloads. A síntese usa a CPU e funciona sem rede depois da preparação.

A imagem Linux bloqueia conexões IPv4 e IPv6 nos processos de síntese e transcrição. A interface e o gerenciador de downloads usam processos separados.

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

## Reaproveitar uma criação

- **Voltar** e o botão de voltar do Android percorrem as telas abertas nesta sessão. No resultado, **Voltar à criação** abre o editor sem cancelar a tarefa.
- Em **Biblioteca → Projetos**, procure pelo nome ou por uma parte do roteiro. A busca ignora acentos e maiúsculas. **Abrir** edita o projeto salvo.
- Para reutilizar uma versão anterior, abra **Biblioteca → Resultados**. **Copiar texto** usa o roteiro daquela geração. **Editar cópia** permite alterar texto, voz ou modelo sem substituir o projeto. Em rede local HTTP, se a cópia automática falhar, o texto fica selecionado para copiar manualmente.
- Para comparar vozes, use **Outras vozes** em um resultado ou projeto. No editor, use **Gerar com outras vozes**. Selecione até 20 gravações. Cada uma recebe uma cópia do roteiro completo, inclusive quando a origem era uma prévia. Todas as falas e marcações de personagem usam a voz escolhida em cada cópia. A fila processa as versões uma por vez. Para aplicar a interpretação original de vários personagens, use **Editar cópia**.
- **Comparar modelos instalados** continua gerando prévias com uma mesma voz em motores diferentes.

## Usuários e Telegram

O primeiro acesso cria uma conta administradora. Em **Ajustes → Usuários**, o administrador cria ou remove contas comuns e administradoras. Cada conta possui seus projetos, mídias, personagens e configuração de Telegram.

Em **Ajustes → Telegram**, informe o token criado pelo `@BotFather` e o Chat ID do destino. O servidor envia a situação do trabalho e um link para abrir o andamento ou os resultados. Nenhum arquivo é anexado ou transferido ao Telegram. Informe o Endereço do aplicativo que funciona no celular; o login normal continua obrigatório. Na ausência de um endereço configurado, novos trabalhos usam o endereço da página de envio. O token fica somente no volume `/data`; ele nunca é enviado ao navegador além da máscara parcial.

## Interface e criação

A interface segue a organização do Sal0-Karaoke, com conteúdo centralizado e três abas: **Criar**, **Biblioteca** e **Ajustes**. Na Biblioteca, vozes, arquivos, resultados e projetos ficam em listas separadas. Prévia e ações extras abrem quando você precisa delas. Adicionar ou editar uma voz usa uma janela própria.

- **Texto em voz:** escolha uma voz salva ou clique em **+ Nova voz**, digite ou importe TXT/SRT, escolha o modelo e clique em **Gerar áudio**. A referência é salva e preparada automaticamente quando necessária.
- **Dublar:** escolha a voz, envie áudio ou vídeo, escolha o modelo e clique em **Gerar vídeo dublado**. Não precisa de SRT.
- **Legendar:** envie áudio ou vídeo, escolha o modelo de transcrição e clique em **Gerar legendas**.
- **Personalizar** reúne reações, tom, ritmo, idioma, formato, nome do áudio e opções de revisão. Começa recolhido. Todos os painéis de Ajustes também começam recolhidos.
- Ao enviar, a tela mostra carregamento até o servidor confirmar a tarefa; em seguida mostra andamento e resultados. **Adicionar outro** abre uma criação vazia e conserva voz, idioma, modelo e preferências. **Ver andamento** permite voltar à tarefa; **Voltar à criação** conserva o rascunho.
- O rascunho salva automaticamente no servidor; um novo rascunho digitado durante uma falha de rede também é salvo após reconectar. Um envio já confirmado não é repetido automaticamente. Atualizar a página restaura os projetos e trabalhos persistentes.

## Atualizar usando latest

```sh
docker compose pull
docker compose up -d
```

No ZimaOS, use a atualização/recriação do aplicativo mantendo o volume de dados. Não basta reiniciar o mesmo container: ele precisa ser recriado com a imagem nova. Os modelos completos em `/data/models` não são baixados novamente ao atualizar. Na primeira atualização de uma imagem que incluía pesos, os modelos que só existiam em `/opt/sal0-models/models` precisam ser baixados uma vez para o volume. As dependências dos motores permanecem na imagem, em camadas anteriores ao código e à versão para permitir reutilização nas atualizações.


Defina `SAL0_AUTO_DOWNLOAD_MODELS=0` para desativar os downloads no início. A variável `SAL0_AUTO_MODELS` aceita identificadores separados por vírgulas.

## Downloads e recuperação da conexão

Se a preparação falhou com `ModuleNotFoundError: No module named 'psutil'`, atualize e recrie o container com a 0.3.8 ou posterior. A dependência faltava no ambiente do Whisper usado antes da clonagem; o nome do perfil de clonagem no trabalho não identifica esse subprocesso de transcrição. Preserve a pasta de dados e use **Tentar novamente/Retomar** no trabalho existente. Os modelos completos são reutilizados.

A preparação transfere um arquivo por vez, com blocos de 256 KiB. O painel mostra o arquivo atual, bytes recebidos, percentual e a fase de conferência dos hashes. Um arquivo completo e verificado é reutilizado, e arquivos parciais do gerenciador Hugging Face são retomados no mesmo volume.

Quando um download fica três minutos sem avanço, o processo é encerrado e a conexão é renovada após um intervalo. Falhas temporárias de rede também agendam nova tentativa, inclusive para downloads iniciados manualmente. O intervalo cresce até cinco minutos. A conferência de hashes informa seu próprio progresso e não é confundida com transferência parada. Use **Pausar download** para suspender também uma nova tentativa já agendada. Arquivos e planos permanecem na pasta de dados.

A tela consulta fila e modelos sem manter conexões abertas por aba. Consultas têm limite de tempo e recuperação automática; uma falha no catálogo não impede mostrar os trabalhos. O rascunho aberto é preservado. Alterações pendentes, inclusive em novos rascunhos, são reenviadas após reconectar; envios de novos trabalhos não são repetidos automaticamente. A página verifica a conexão ao voltar para o primeiro plano ou recuperar a rede. O botão **Reconectar** continua disponível.

## Instalar por linha de comando

Os identificadores são `moss-nano`, `kitten-2`, `omnivoice-br`, `pocket-6`, `pocket-24`, `f5-br` e `whisper-large-v3-turbo`. Para instalar um perfil manualmente, consulte a licença e use o identificador desejado.

```sh
docker exec -u 1000 -e HF_HUB_OFFLINE=0 sal0-voz python -m scripts.models plan moss-nano
docker exec -u 1000 -e HF_HUB_OFFLINE=0 sal0-voz python -m scripts.models install moss-nano --accept-license
docker exec -u 1000 sal0-voz python -m scripts.models verify moss-nano
```

## Personagens e clonagem

1. Envie áudio ou vídeo com fala limpa em Biblioteca → Vozes → Adicionar voz, ou escolha um arquivo da Biblioteca. O app extrai e converte o áudio automaticamente.
2. Crie um personagem, informe a origem, selecione o áudio; a transcrição é opcional.
3. Em Criar → Texto em voz, selecione o personagem, idioma e modelo instalado.
4. Comece com uma frase curta. Ouça e avalie conteúdo, semelhança e naturalidade.

Editar um personagem cria outra versão. O trabalho já enviado preserva a referência original.

O histórico mostrado na interface é paginado no banco, sem carregar snapshots completos na RAM. Os arquivos enviados ao Telegram são lidos em blocos de 256 KiB. Os arquivos de áudio de trabalho ficam em /data/jobs até a exclusão do resultado; os arquivos temporários de decodificação do Whisper são removidos ao encerrar o processo.

## Roteiros e VoiceScript

```text
[idioma=pt-BR]
Olá! [pausa=450ms]
[ritmo=0.95]Esta frase é um pouco mais lenta.[/ritmo]
[volume=-3]Esta frase tem ganho menor.[/volume]
```

`[personagem=ID]` muda o personagem; use o ID do catálogo/API. Ritmo de 0.8 a 1.2 e volume de -24 a +6 dB usam pós-processamento FFmpeg. Use `\[` e `\]` para colchetes literais.

Tags desconhecidas, emoções, tons e nomes de reações inexistentes causam erro explícito. O aplicativo não as envia como fala. Não há cota de caracteres, mas tempo, memória e disco limitam os projetos. Os blocos são pequenos para o motor; o original é preservado.

O editor salva o rascunho no servidor após uma breve pausa, inclusive antes de clicar em Salvar projeto. Duplicar cria projeto independente. Resultados anteriores permanecem na Biblioteca.

## Legendas

Escolha Gerar legendas, mídia e idioma. O padrão é Faster-Whisper large-v3-turbo, em CPU INT8 com até três threads. A fila gera SRT e VTT; revise nomes, pontuação e tempos. O pipeline segue [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper). Projetos com outro modelo escolhido explicitamente mantêm essa opção.

O SRT de TTS acompanha os tempos de cada trecho gerado, incluindo pausas inseridas; não é alinhamento por palavra. As quebras editoriais e velocidade de leitura ainda precisam de revisão.

Importe um SRT para editar início, fim, texto e personagem. A API permite baixar o SRT/VTT revisado em `/api/projects/ID/subtitles/srt` ou `vtt`.

## Dublagem

1. Abra Criar → Dublar e escolha ou envie a voz.
2. Envie o vídeo ou áudio original e escolha o idioma da fala. O SRT é opcional. Sem SRT, o app transcreve com Faster-Whisper large-v3-turbo e dubla o texto detectado. Não traduz a mídia. Com SRT, usa o texto/tempos revisados e permite personagem por fala.
3. Selecione o modelo de clonagem. Para manter música e efeitos, importe uma faixa de ambiente já separada.
4. Gere o vídeo e ouça o resultado.

Sem ambiente separado, a faixa original de áudio é substituída. Não há separação automática nesta versão. As falas ficam ancoradas aos tempos detectados ou do SRT; não são concatenadas de forma a deslocar falas posteriores. Sobreposições exigem revisão. H.264/yuv420p é copiado sem reencodar. Outros formatos reconhecidos são convertidos automaticamente para MP4 H.264/AAC. Lip sync visual não está incluído.

No modo automático, o app ajusta o ritmo de cada fala para caber na janela sem cortar o texto. Confira a transcrição e a naturalidade. No modo com SRT revisado, se uma fala exceder sua janela em mais de 10%, o trabalho falha com indicação do trecho; edite o texto/tempos e gere outra versão. Não corta palavras. Dentro de 10%, usa ajuste moderado de ritmo. O usuário deve ouvir a naturalidade.

## Fila, reinício e recursos

Uma tarefa pesada por vez, incluindo exportação. Fechar o navegador não encerra a fila. Pausar/cancelar encerra o subprocesso e seus descendentes. Os blocos confirmados são preservados. Retomar confere o hash antes de reaproveitar cada bloco.

Reiniciar o container recupera trabalhos interrompidos. Exportações parciais são refeitas. Erros preservam entradas e referências. O diagnóstico do trabalho mostra o log local, acessível somente ao proprietário.

## Backup e restauração

Pare o app antes de criar/restaurar para obter um conjunto consistente de banco e arquivos. Guarde o ZIP fora do volume de dados:

```sh
docker stop sal0-voz
docker run --rm -v /DATA/AppData/sal0-voz:/data -v /CAMINHO/DOS/BACKUPS:/backup ghcr.io/sal0-apps/sal0-voz:latest python -m scripts.backup create /backup/sal0-voz.zip
docker start sal0-voz
```

O diretório de backup precisa permitir escrita ao UID 1000. O ZIP inclui banco, mídia, projetos, trabalhos e exportações. Modelos não são duplicados; suas revisões e hashes ficam no manifesto. Copie `models/` separadamente para backup offline completo.

Restaure em pasta nova/vazia:

```sh
docker run --rm -v /CAMINHO/DOS/BACKUPS:/backup:ro -v /DATA/AppData/sal0-voz-restaurado:/restore ghcr.io/sal0-apps/sal0-voz:latest python -m scripts.backup restore /backup/sal0-voz.zip --destination /restore
```

Prepare a pasta /restore com permissão de escrita do UID 1000. Confira os arquivos, recoloque os modelos nas revisões registradas e só então mude o volume do Compose. Sessões antigas são invalidadas na restauração; a senha do proprietário é preservada. O importador valida nomes e hashes e rejeita caminhos que escapam da pasta.

## Instalação offline

Em uma máquina conectada, prepare a imagem e os modelos, verifique hashes e exporte:

```sh
docker pull ghcr.io/sal0-apps/sal0-voz:latest
docker save ghcr.io/sal0-apps/sal0-voz:latest -o sal0-voz-latest.tar
```

Com o app conectado, prepare os modelos desejados em Ajustes, aguarde os downloads completos e pare o container. Copie a pasta `models/` do volume separadamente, pois `docker save` não inclui os pesos. Leve a imagem, os modelos e o Compose ao servidor. Use `docker load -i sal0-voz-latest.tar`, coloque os modelos na pasta de dados com permissão para UID 1000 e inicie. Os ícones internos e demais recursos web são locais. O painel do ZimaOS usa a URL de ícone do GitHub; para painel totalmente sem rede, configure seu ícone local no ZimaOS.

As flags offline impedem downloads pelas bibliotecas compatíveis; **não são um firewall**. A telemetria de Hugging Face, Gradio e ONNX Runtime é desativada no motor. O workflow verifica a inicialização e os ambientes de CPU com `--network none`, sem carregar modelos neurais; a homologação no servidor deve manter acesso LAN e bloquear saída externa.

## Diagnóstico da máquina alvo

```sh
docker exec sal0-voz python -m scripts.benchmark
```

O relatório fica em `/data/benchmark-hardware.json`. Registre também versão do ZimaOS/Docker, containers concorrentes e disco escolhido. Compare os modelos separadamente em português e inglês, com frases curtas, narração e cenas. Avalie 1/2/4 threads e memória de pico. Não use apenas velocidade para escolher o motor.

## Atualização e rollback

Faça backup, pare o app, atualize a tag `latest` e recrie; para rollback, use uma tag fixa publicada. Preserve /data. Nunca use somente latest como forma de recuperar instalação. Esquema atual: SQLite user_version=1, criado idempotentemente na inicialização. Uma versão futura com migração deve documentar compatibilidade e recuperação.

## Limites desta entrega
## Reações e nomes dos áudios

Em Personalizar → Roteiro, escolha uma das 33 reações e clique em Inserir com a voz escolhida. Por exemplo:

```text
Olá! [reacao=risada] Isso doeu. [reacao=gemido]
```

A tag solicita uma reação ao mesmo modelo e com a mesma referência de voz da fala naquele ponto. Ritmo, volume, pausas e personagem continuam valendo. As legendas identificam a reação, como [risada]. Também é possível gerar apenas reações: escolha primeiro uma voz com referência e o modelo; ele será carregado normalmente.

Kitten e OmniVoice BR aceitam marcações nativas de reação. As demais reações usam vocalizações aproximadas.

## Aplicativo Android

Baixe [Sal0 Voz Android](https://github.com/Sal0-Apps/Sal0-Voz/releases/tag/android-v0.3.1) e configure o endereço local do servidor. Endereço externo e SSID são opcionais. Uploads e downloads usam o servidor; fechar o APK não cancela trabalhos. Consulte [instruções do cliente](android/README.md).

## Fluxo simplificado e exclusão de vários itens

1. Escolha uma voz salva; para uma nova voz, clique em + Nova voz e envie a referência.
2. Para criar áudio, digite o texto ou importe TXT/SRT. Para dublar, envie áudio/vídeo ou escolha da biblioteca. O áudio original é transcrito automaticamente, sem SRT obrigatório.
3. Escolha o modelo e confira o resultado com uma prévia antes de gerar o áudio completo.
4. Gere. O nome do arquivo é opcional; fica em Personalizar → Nome do áudio e projeto.

Dublar vídeo preserva a imagem e substitui a faixa de voz. Dublar áudio gera um MP4 com fundo simples. Revisar falas, importar SRT e adicionar ambiente são opções avançadas, recolhidas por padrão. Escolher outro arquivo limpa as falas revisadas do anterior.

Em Biblioteca → Vozes, Arquivos ou Resultados, clique em Selecionar, marque os itens e clique em Excluir selecionados. Todas/Todos marca apenas os itens carregados; Carregar mais permite ampliar a seleção. O app confirma a lista antes de excluir. Arquivos usados por vozes salvas ou trabalhos retomáveis são preservados, com indicação de como liberar. Um trabalho em execução deve ser cancelado e encerrado antes de excluir seus resultados.

Excluir uma voz mantém o arquivo original e as vozes usadas nos trabalhos já enviados. Excluir resultados remove as exportações e o progresso, preservando o projeto e os originais. Seleções removidas são limpas dos projetos; o texto continua salvo.

O aviso Not Found ao recarregar foi corrigido na 0.3.2. Atualizar a página restaura os projetos e trabalhos gravados em /data. Se uma conexão falhar, use Reconectar. Ao atualizar o container, mantenha o mesmo volume de dados.
