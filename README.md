# DragonMacro v1.0.3

Suite desktop **Rede Dragon** em Português (PT-BR) unificando:

1. **Multi-Roblox integrado** — Gerenciador de contas (cookies protegidos via Windows DPAPI), controle do mutex `ROBLOX_singletonMutex`, lançador por Place ID / servidor privado, detector multi-janelas, acoplamento `800x599` e organização em grade (*Tile*).
2. **Motor de Macro Multi-Jogos + Anime Adventures nativo** — Gravador de rotas e cliques, motor de visão (FindText + OpenCV + RapidOCR), overlay transparente de posicionamento + gerador de padrões, Build Orders declarativas, watchdog anti-travamento e auto-rejoin. Inclui importador opcional de ativos declarativos (rotas/padrões/imagens) de `NITMAS-Free-v0.43.0.zip`.
3. **Loja Comunitária DragonHub** — Catálogo por jogo (`Place ID`) para publicar, baixar, instalar e compartilhar packs seguros `.dmacro` ou códigos `DRAGON-...` (sem segredos ou código executável).
4. **Hub de Notificações Multi-Canal** — Envio de eventos e capturas de tela para:
   - **DragonTalk** (Webhook direto, pareamento simples via Central Rede Dragon ou API REST autenticada em canal/DM com anexo)
   - **Discord** (Webhook com embeds, menção por ID e screenshot)
   - **Telegram** (Bot API com detecção automática de Chat ID e envio de foto)
   - **WhatsApp** (opções seguras: CallMeBot, Evolution API / WAHA com foto, Meta Cloud API oficial e Webhook Central Rede Dragon)

## Como executar

- **Pacote PC (zip):** extraia `dist/DragonMacro-PC.zip` e rode `Instalar e Abrir.cmd` — ele cria o `.venv`, instala as dependências com OCR e abre a interface. No ambiente já instalado, use `Abrir DragonMacro.cmd`.
- **Interface Desktop:** dê dois cliques em `Abrir DragonMacro.cmd` ou execute:
  ```powershell
  .\.venv\Scripts\python.exe run_dragonmacro.py
  ```
- **Autodiagnóstico CLI:**
  ```powershell
  .\.venv\Scripts\python.exe run_dragonmacro.py --check
  ```
- **Importar ativos declarativos do Anime Adventures (opcional):**
  ```powershell
  .\.venv\Scripts\python.exe run_dragonmacro.py --import-nitmas
  ```
- **Servidor local da Loja Comunitária (opcional):**
  ```powershell
  .\.venv\Scripts\python.exe run_dragonmacro.py --hub-server --host 127.0.0.1 --port 8795
  ```

## Testes automatizados

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Backend Emulador (segundo plano)

A partir da v1.1 o DragonMacro pode rodar o macro dentro de um emulador Android
(MuMu Player) em vez de controlar a janela nativa do Roblox. Nesse modo o mouse e o
teclado do Windows ficam totalmente livres — dá para minimizar o emulador e seguir
usando o PC.

- **Como funciona:** `adb exec-out screencap` para ler a tela e
  `adb shell input motionevent/tap/swipe/keyevent` para agir. Nenhuma injeção no
  processo do Roblox.
- **Resolução:** o emulador é fixado em `800x600` paisagem, que casa com o baseline
  `800x599` usado pelas coordenadas do controlador de Anime Adventures.
- **Multi-instância:** cada instância do MuMu expõe uma porta ADB própria
  (`16384`, `16385`, ...) descoberta automaticamente via `MuMuManager info`.
- **Latência medida:** captura ~250 ms/frame, toque ~100 ms, shell persistente
  (~1 ms de overhead por comando em vez de ~36 ms de spawn).

Abra a aba **Emulador**, escolha a instância e clique em *Conectar ao MuMu*. O botão
*Forçar Paisagem* reaplica `800x600` se o app girar a tela.
