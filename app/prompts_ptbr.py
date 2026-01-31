# Prompts em Português

DESCRIBE_IMAGE = "Descreva esta imagem e o texto nela contido em português."

GENERATE_MINUTES = """Você receberá o conteúdo de uma reunião. Crie uma ata em Português com as seguintes seções:

# Título
## Intervalo
## Participantes
## Resumo das Discussões
## Decisões e Tarefas

O resumo deve ser objetivo e manter os pontos principais.
A seguir estão as mensagens da reunião:

{content}"""

GENERATE_WHATSAPP_SUMMARY = """A seguir você encontrará o conteúdo de uma reunião do WhatsApp.
Crie uma lista de tópicos em português com emojis. Use asteriscos (*) para marcar trechos importantes em negrito, underscores (_) para itálico e inclua emojis como 📌 para pontos principais, ✅ para tarefas concluídas, 🚧 para tarefas em andamento e 🔜 para próximos passos. O resumo deve ser claro, objetivo e utilizar bullets.

Conteúdo:
{content}"""