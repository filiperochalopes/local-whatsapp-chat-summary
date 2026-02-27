# Evolution API + MLX Summarization

Ferramenta CLI para capturar mensagens do WhatsApp via Evolution API, processar mídias (áudio/imagem) localmente com MLX (Apple Silicon) e gerar atas e resumos inteligentes.

## Estrutura do Projeto

```
project/
├── .env                 # Configurações (Crie a partir do exemplo)
├── requirements.txt     # Dependências Python
├── app/
│   ├── main.py          # Ponto de entrada da CLI (Typer)
│   ├── evolution_client.py # Cliente da API Evolution
│   ├── media_pipeline.py   # Processamento MLX (Whisper, VLM, LLM)
│   └── ...
└── data/                # Arquivos gerados (messages.txt, ata.md, etc)
```

## Pré-requisitos

- Python 3.10+
- macOS com Apple Silicon (M1/M2/M3)
- Ambiente Conda (recomendado)
- Evolution API rodando e configurada

## Instalação

1. Crie e ative o ambiente:
   ```bash
   conda create -n mlx python=3.11
   conda activate mlx
   ```

2. Instale as dependências:
   ```bash
   pip install -r requirements.txt
   ```
   *Nota: O `ffmpeg` é necessário para o Whisper. Instale com `brew install ffmpeg` se ainda não tiver.*

3. Configure o ambiente:
   Edite o arquivo `.env` com suas credenciais da Evolution API e datas desejadas.

## Uso

A ferramenta possui comandos para configurar o chat alvo, capturar mensagens e gerar relatórios.
Execute a partir da raiz do projeto:

### 0. Configurar Chat Alvo (JID)
Busca interativamente o JID de um contato ou grupo e salva no `.env`.
```bash
# Listar todos os chats (com paginação)
python -m app.main set-jid

# Buscar por nome ou número
python -m app.main set-jid "Nome do Grupo"
```

### 1. Configurar Intervalo de Datas
Define interativamente o início e fim da busca de mensagens.
```bash
python -m app.main set-time
```

### 2. Exportar Mensagens
Busca mensagens, transcreve áudios e descreve imagens.
```bash
python -m app.main export
# Ou com opções
python -m app.main export --start 2025-01-01 --end 2025-01-07 --limit 1000
```
`--limit` define o tamanho do lote por requisição na API (paginação), não um teto global.

### 2. Gerar Ata
Lê o arquivo exportado e gera uma ata em Markdown.
```bash
python -m app.main minutes
```

### 3. Gerar Resumo WhatsApp
Lê o arquivo exportado e gera um resumo em tópicos com emojis.
```bash
python -m app.main summary
```

## Personalização

- **Modelos**: Altere os modelos MLX no arquivo `.env` (WHISPER_MODEL, LLM_MODEL_TEXT, etc).
- **Descrição de imagem truncada**: aumente `LLM_MAX_TOKENS_IMAGE_DESCRIPTION` no `.env`.
- **Prompts**: Edite `app/prompts_ptbr.py` para ajustar o estilo dos resumos.
