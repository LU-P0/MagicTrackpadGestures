# Magic Trackpad Gestures

Estúdio visual **zero dependências externas** para gravar gestos personalizados no **Apple Magic Trackpad 2** (e trackpads Apple no macOS), com suporte a **1 a 5 dedos**, **botões virtuais em grade `4×4` (`Segurar + Tocar/Repetir`)**, **Hold-to-Repeat** e **feedback háptico (Taptic Engine)** no Windows.

Funciona com **1 clique** no **Windows** e no **macOS**, usando apenas Python 3 (stdlib) + interface web local em modo aplicativo.

---

## Gestos já incluídos como preset

Ao abrir em qualquer computador novo, o app já inicia com estes **5 gestos ativos** ([gestures.default.json](gestures.default.json)):

| Gesto | Como fazer | Ação padrão | Repetir ao segurar | Háptico (Win) |
| --- | --- | --- | --- | --- |
| **5 dedos — Pinça fechando** | Junte os 5 dedos | Visão de Tarefas / Mission Control | Não | Forte |
| **5 dedos — Pinça abrindo** | Abra os 5 dedos | Mostrar Área de Trabalho / Mesa | Não | Forte |
| **Volume − (`1D + 1A`)** | Segure um dedo no quadrante **`1D`** e toque/segure **`1A`** | Diminuir volume | Sim (`95 ms`) | Leve |
| **Volume + (`1D + 2A`)** | Segure um dedo no quadrante **`1D`** e toque/segure **`2A`** | Aumentar volume | Sim (`95 ms`) | Leve |
| **Play / Pause (`1D + 3A`)** | Segure um dedo no quadrante **`1D`** e toque **`3A`** | Play / Pause mídia | Não | Médio |

Grade `4×4` do trackpad:
```text
 1A  |  2A  |  3A  |  4A
 1B  |  2B  |  3B  |  4B
 1C  |  2C  |  3C  |  4C
 1D  |  2D  |  3D  |  4D
```

---

## Início rápido (1 clique)

### Requisito único
- **Python 3** instalado (nenhum `pip install` necessário!).

### Windows 11 (AMD64 / ARM64)
1. *(Primeira vez no PC)* Execute **`setup_windows.ps1`** (clique direito → *Executar com o PowerShell*).
   - Baixa e instala automaticamente o driver oficial assinado pela Microsoft de [vitoplantamura/MagicTrackpad2ForWindows](https://github.com/vitoplantamura/MagicTrackpad2ForWindows).
   - Ativa `AllowNonAdminAccess=1` nos drivers Bluetooth/USB para o **feedback háptico** funcionar sem rodar o app como Administrador.
2. Dê duplo clique em **`Start Windows.bat`**.
   - Abre a interface em janela de aplicativo dedicada (Chrome/Edge `--app=`) e captura os gestos globalmente em segundo plano.

### macOS (Apple Silicon / Intel)
1. Dê duplo clique em **`Start macOS.command`**.
   - *(Se o macOS bloquear na primeira vez: clique direito → **Abrir**, ou rode `chmod +x "Start macOS.command"` no Terminal.)*
2. Conceda permissão de **Acessibilidade** ao Terminal/Python em *Ajustes do Sistema → Privacidade e Segurança → Acessibilidade* (necessária para disparar atalhos de teclado).
   - O backend usa `MultitouchSupport.framework` via `ctypes` (sem compilar nada) e `osascript` para volume/mídia/atalhos nativos.

---

## Recursos

- **Visualização ao vivo** do trackpad (`4×4` com rótulos `1A..4D`), mostrando até 5 dedos, pressão, rastro e destaque automático dos botões ativos quando você segura uma âncora como `1D`.
- **Gravador de gestos livres**: faça pinça, rotação, deslize, toque, clique físico ou desenho livre e associe a qualquer ação.
- **Botões virtuais (`Segurar + tocar quadrante`)**: escolha qualquer par de quadrantes na grade `4×4` para criar novas camadas de atalhos.
- **Hold-to-Repeat configurável** (`50–300 ms`) — segure `1D + 1A` ou `1D + 2A` para descer/subir o volume continuamente.
- **Feedback háptico real (Taptic Engine)** no Windows (`Desligado`, `Leve`, `Médio`, `Forte`) com botão **Vibrar** para testar na hora.
- **Ações configuráveis**: ações rápidas do sistema, atalhos de teclado customizados (com botão *Gravar teclas*), abrir programas/comandos ou abrir URLs.
- **Iniciar automaticamente com o sistema**: atalho na pasta *Startup* (Windows) ou `LaunchAgent` (macOS).
- **Log ao vivo**: inspecione score de correspondência, abertura (`spread`), rotação e duração de cada gesto.

---

## Estrutura do projeto

```text
├── Start Windows.bat       # Launcher 1-clique (Windows)
├── Start macOS.command     # Launcher 1-clique (macOS)
├── setup_windows.ps1       # Instala driver MS-Signed + AllowNonAdminAccess
├── launcher.pyw            # Inicializador sem console
├── server.py               # Servidor HTTP + SSE + início automático Win/Mac
├── input_backend.py        # Seletor automático Raw Input (Win) / Multitouch (macOS)
├── raw_input.py            # Backend Windows Raw Input (HID 0x0D / 0x05)
├── mac_input.py            # Backend macOS MultitouchSupport.framework
├── gestures.py             # Motor de gestos, grade 4x4 e Hold-to-Repeat
├── gestures.default.json   # Os 5 presets prontos de fábrica
├── actions.py              # Executor de ações (Win32 SendInput / macOS osascript)
├── haptics.py              # Taptic Engine (Windows IOCTL/Pipe; fallback silencioso no macOS)
└── static/                 # Interface web moderna (HTML/CSS/JS)
```

> As suas personalizações ficam salvas em `gestures.json` (ignorado pelo Git). Para voltar aos presets originais, basta apagar `gestures.json` e reabrir o app.

---

## Notas de compatibilidade

- **Windows 11:** testado com **Magic Trackpad 2 USB-C (Bluetooth, `PID 0324`)**, driver `vitoplantamura/MagicTrackpad2ForWindows v2.3.1`, incluindo Raw Input, grade `4×4`, Hold-to-Repeat e feedback háptico via Taptic Engine.
- **macOS:** backend implementado via `MultitouchSupport.framework` + `osascript` (volume nativo, mídia Music/Spotify e atalhos `System Events`). Como foi escrito a partir do Windows, ainda não foi testado fisicamente em um Mac — caso algum `key code` ou permissão precise de ajuste fino no macOS, abra uma issue. Háptico programático no macOS faz fallback silencioso para não interromper os gestos.

---

## Créditos e Licença

- Baseado no excelente driver [vitoplantamura/MagicTrackpad2ForWindows](https://github.com/vitoplantamura/MagicTrackpad2ForWindows) (fork de `imbushuo/mac-precision-touchpad`).
- Licenciado sob a [MIT License](LICENSE).
