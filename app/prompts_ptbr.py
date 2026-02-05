# Prompts em Português

DESCRIBE_IMAGE = "Descreva esta imagem e o texto nela contido em português."

GENERATE_MINUTES = """Você receberá o conteúdo de uma reunião. Crie uma ATA EXAUSTIVA e bem estruturada em Markdown, seguindo RIGOROSAMENTE as instruções abaixo.

Não inclua blocos de raciocínio, nem tags como <think>.

### 1. Título
O título deve seguir exatamente este formato:
`Ata - Decisões e manifestações - {intervalo} - [Uma frase curta resumindo a decisão/discussão mais importante]`

### 2. Participantes
Liste os participantes. Se encontrar "Você", substitua por "Autor (Filipe Lopes)". Mantenha os outros nomes como aparecem.

### 3. Estrutura do Conteúdo
Organize o conteúdo nas seguintes seções:

**Resumo das Discussões**
- Não resuma demais. Reorganize o conteúdo de forma lógica, detalhando todos os pontos discutidos.
- Se houver citações importantes, inclua.

**Regras e Mecânicas de Jogo (Se houver)**
- Esta é uma seção CRÍTICA. Discrimine detalhadamente todas as regras, mecânicas, classes de personagens, habilidades e exemplos citados.
- Use sub-tópicos para organizar (ex: Classes, Sistema de Evolução, Tabuleiro).

**Decisões e Tarefas**
- Liste todas as decisões tomadas.
- Liste as tarefas como um checklist Markdown: `[ ] Tarefa a ser feita`.

**Links e Recursos**
- Liste todos os links compartilhados ou mencionados (ex: Notion, Instagram, Drive).
- Se uma página foi criada, marque como atividade feita e inclua o link aqui.

### Conteúdo da Reunião:
{content}"""

GENERATE_WHATSAPP_SUMMARY = """Crie um resumo das mensagens de uma reunião do WhatsApp para o período de {intervalo}.

Não inclua blocos de raciocínio, nem tags como <think>.

O título do resumo deve ser exatamente: *Resumo das pautas – {intervalo}*

Siga RIGOROSAMENTE as regras de formatação do WhatsApp:
- Use *asteriscos* para negrito: *texto*
- Use _undescores_ para itálico: _texto_
- Use ~tils~ para tachado: ~texto~
- Use ```três crases``` para monoespaçado: ```texto```
- NÃO use títulos markdown (como # ou ###).
- Use o caractere • para listas de itens.
- Adicione uma linha com "---" entre CADA seção do resumo.

Estrutura esperada:
*Resumo das pautas – {intervalo}*

📌 *Pontos principais*
• item

---

✅ *Concluídos*
• item

---

🚧 *Em andamento*
• item

---

🔜 *Próximos passos*
• item

---

📘 *Conteúdo discutido*
• Descrição detalhada do que foi conversado.

Conteúdo:
{content}"""
