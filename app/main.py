import os
import typer
import base64
import tempfile
from typing import Optional
from datetime import datetime

from app.constants import (
    MESSAGES_START, MESSAGES_END, MESSAGES_FILE, ATA_FILE, SUMMARY_FILE,
    EVOLUTION_INSTANCE, EVOLUTION_TOKEN, EVOLUTION_BASE_URL
)
from app.evolution_client import fetch_messages, fetch_media_base64, fetch_chats
from app.media_pipeline import transcribe_audio, describe_image, generate_text
from app.exporters import save_text, load_lines, extract_metadata
from app.prompts_ptbr import GENERATE_MINUTES, GENERATE_WHATSAPP_SUMMARY
from app.env_utils import update_env_file

app = typer.Typer(help="Ferramenta para gestão de mensagens e atas (Evolution API + MLX).")

@app.command(name="set-jid")
def set_jid_command(query: Optional[str] = typer.Argument(None, help="Nome ou número para busca inicial")):
    """
    Busca e define o CHAT_JID no arquivo .env.
    """
    chats = fetch_chats()
    if not chats:
        typer.echo("Nenhum chat encontrado ou erro na conexão.")
        raise typer.Exit(1)

    # Função auxiliar para extrair dados relevantes
    def get_chat_info(c):
        # O JID que contém o número é o remoteJid. O 'id' costuma ser interno da Evolution v2.
        jid = c.get("remoteJid") or c.get("id") or ""
        
        # Nome de contato (name) ou Apelido público (pushName)
        name = c.get("name")
        push_name = c.get("pushName")
        
        display_name = name or push_name or "Sem Nome"
        
        return jid, display_name, name, push_name

    # Filtragem inicial se houver query
    filtered_chats = chats
    if query:
        q_lower = query.lower()
        temp_filtered = []
        for c in chats:
            jid, display_name, name, push_name = get_chat_info(c)
            
            # Busca no JID (número), Nome ou Apelido
            match_jid = q_lower in jid.lower()
            match_name = q_lower in (name or "").lower()
            match_push = q_lower in (push_name or "").lower()
            
            if match_jid or match_name or match_push:
                temp_filtered.append(c)
        
        if not temp_filtered:
            typer.echo(f"❌ Nenhum chat encontrado com o termo '{query}'.")
            typer.echo("Dica: Tente buscar por parte do nome ou número.")
            raise typer.Exit(0)
        
        filtered_chats = temp_filtered

    # Paginação
    page_size = 10
    total = len(filtered_chats)
    current_page = 0
    
    while True:
        start_idx = current_page * page_size
        end_idx = start_idx + page_size
        page_items = filtered_chats[start_idx:end_idx]
        
        typer.clear()
        typer.echo(f"--- Seleção de Chat ({start_idx+1}-{min(end_idx, total)} de {total}) ---")
        
        # Exibe itens da página com índice absoluto
        for idx, chat in enumerate(page_items):
            abs_index = start_idx + idx
            
            jid, display_name, _, _ = get_chat_info(chat)
            
            is_group = "@g.us" in jid
            tipo = "[Grupo]" if is_group else "[Privado]"
            
            typer.echo(f"{abs_index + 1}. {tipo} {display_name} ({jid})")
            
        typer.echo("\nOpções:")
        if end_idx < total:
            typer.echo("n: Próxima página")
        if current_page > 0:
            typer.echo("p: Página anterior")
        typer.echo("q: Sair")
        typer.echo("Digite o NÚMERO do chat para selecionar.")
        
        choice = typer.prompt("Sua escolha")
        
        if choice.lower() == 'q':
            typer.echo("Operação cancelada.")
            break
        elif choice.lower() == 'n' and end_idx < total:
            current_page += 1
        elif choice.lower() == 'p' and current_page > 0:
            current_page -= 1
        elif choice.isdigit():
            sel_idx = int(choice) - 1
            if 0 <= sel_idx < total:
                selected_chat = filtered_chats[sel_idx]
                # Pega o JID correto para salvar
                selected_jid, selected_name, _, _ = get_chat_info(selected_chat)
                
                typer.echo(f"Você selecionou: {selected_name} ({selected_jid})")
                confirm = typer.confirm("Deseja salvar este JID no arquivo .env?")
                
                if confirm:
                    update_env_file("CHAT_JID", selected_jid)
                    typer.echo(f"✅ .env atualizado com sucesso! CHAT_JID={selected_jid}")
                    break
            else:
                typer.echo("❌ Número inválido.")
                input("Pressione Enter para continuar...")
        else:
            typer.echo("❌ Opção inválida.")
            input("Pressione Enter para continuar...")

@app.command(name="set-time")
def set_time_command():
    """
    Define o intervalo de datas (MESSAGES_START e MESSAGES_END) no arquivo .env.
    """
    from datetime import datetime
    
    # Valores atuais
    current_start = MESSAGES_START or datetime.now().strftime("%Y-%m-01")
    current_end = MESSAGES_END or datetime.now().strftime("%Y-%m-%d")

    typer.echo("--- Configuração de Intervalo de Datas ---")
    typer.echo("Formato aceito: YYYY-MM-DD")
    
    # Loop para Data de Início
    while True:
        start_input = typer.prompt(f"Data de Início", default=current_start)
        try:
            # Validação simples
            datetime.strptime(start_input, "%Y-%m-%d")
            break
        except ValueError:
            typer.echo("❌ Formato inválido! Use YYYY-MM-DD (ex: 2025-01-01)")

    # Loop para Data de Fim
    while True:
        end_input = typer.prompt(f"Data de Fim   ", default=current_end)
        try:
            dt_end = datetime.strptime(end_input, "%Y-%m-%d")
            dt_start = datetime.strptime(start_input, "%Y-%m-%d")
            
            if dt_end < dt_start:
                typer.echo("❌ A data final não pode ser anterior à data inicial.")
                continue
            break
        except ValueError:
            typer.echo("❌ Formato inválido! Use YYYY-MM-DD (ex: 2025-01-31)")

    # Salvar
    if start_input != MESSAGES_START or end_input != MESSAGES_END:
        update_env_file("MESSAGES_START", start_input)
        update_env_file("MESSAGES_END", end_input)
        typer.echo(f"\n✅ .env atualizado com sucesso!")
        typer.echo(f"   MESSAGES_START={start_input}")
        typer.echo(f"   MESSAGES_END={end_input}")
    else:
        typer.echo("\nNenhuma alteração realizada.")

@app.command()
def export(
    start: str = typer.Option(MESSAGES_START, help="Data de início (YYYY-MM-DD)"),
    end: str = typer.Option(MESSAGES_END, help="Data de fim (YYYY-MM-DD)"),
    limit: int = typer.Option(2000, help="Limite de mensagens"),
    output: str = typer.Option(MESSAGES_FILE, help="Arquivo de saída")
):
    """
    Busca mensagens, converte mídias e exporta para TXT.
    """
    if not start or not end:
        typer.echo("Erro: Defina MESSAGES_START e MESSAGES_END no .env ou passe via argumentos.")
        raise typer.Exit(code=1)

    typer.echo(f"Buscando mensagens de {start} a {end}...")
    msgs = fetch_messages(start, end, limit)
    
    if not msgs:
        typer.echo("Nenhuma mensagem encontrada no período.")
        return

    linhas = []
    typer.echo(f"Processando {len(msgs)} mensagens...")

    for i, msg in enumerate(msgs):
        # Timestamp
        ts = msg.get("messageTimestamp") or msg.get("timestamp")
        try:
            ts = int(ts)
            # Heurística para ms vs s
            if ts > 100000000000:
                dt = datetime.fromtimestamp(ts / 1000.0)
            else:
                dt = datetime.fromtimestamp(ts)
            dt_iso = dt.isoformat()
        except:
            dt_iso = "UNKNOWN_DATE"

        # Sender
        sender = msg.get("pushName") or msg.get("from") or msg.get("participant") or "Unknown"
        # Limpa o sender se for numero (remove server)
        if "@" in sender:
            sender = sender.split("@")[0]

        # Content Logic
        msg_type = msg.get("messageType") or msg.get("type")
        conteudo = ""
        
        # Text & Links
        if msg_type in ("conversation", "extendedTextMessage", "text", "chat"):
            # Tenta pegar de vários lugares
            m = msg.get("message", {})
            
            # Prioridade 1: Texto direto
            conteudo = (
                m.get("conversation") or 
                m.get("extendedTextMessage", {}).get("text") or
                msg.get("text") or 
                msg.get("body")
            )
            
            # Prioridade 2: Metadados de Link (Youtube etc)
            if not conteudo or msg_type == "extendedTextMessage":
                ext = m.get("extendedTextMessage", {})
                matched = ext.get("matchedText")
                url = ext.get("canonicalUrl")
                title = ext.get("title")
                desc = ext.get("description")
                
                parts = []
                if conteudo: parts.append(conteudo)
                if matched and matched not in (conteudo or ""): parts.append(f"Link: {matched}")
                if url and url not in (conteudo or "") and url != matched: parts.append(f"URL: {url}")
                if title: parts.append(f"Título: {title}")
                
                if parts:
                    conteudo = " | ".join(parts)

        # Protocol Messages (History Sync, Revoke, etc)
        elif msg_type == "protocolMessage":
            proto = msg.get("message", {}).get("protocolMessage", {})
            ptype = proto.get("type")
            # Mapeamento básico de tipos comuns se possível, ou usa o raw
            conteudo = f"[Protocolo: {ptype}]"

        # Image
        elif msg_type in ("imageMessage", "stickerMessage", "image"):
            mid = msg.get("key", {}).get("id") or msg.get("id")
            if mid:
                print(f"[{i+1}/{len(msgs)}] Baixando imagem {mid}...")
                media_info = fetch_media_base64(mid, convert_to_mp4=False)
                if media_info and media_info.get("base64"):
                    try:
                        raw = base64.b64decode(media_info["base64"])
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
                            tmp.write(raw)
                            temp_path = tmp.name
                        
                        print(f"  > Descrevendo imagem...")
                        desc = describe_image(temp_path)
                        conteudo = f"[Imagem Descrita: {desc}]"
                        os.unlink(temp_path)
                    except Exception as e:
                        conteudo = f"[Erro ao processar imagem]" # Detalhe no terminal via stderr
                else:
                    conteudo = "[Falha ao baixar imagem]"
            else:
                conteudo = "[Imagem sem ID]"

        # Audio
        elif msg_type in ("audioMessage", "voiceMessage", "ptt", "audio"):
            mid = msg.get("key", {}).get("id") or msg.get("id")
            if mid:
                print(f"[{i+1}/{len(msgs)}] Baixando áudio {mid}...")
                # convertToMp4=True as vezes ajuda compatibility, mas whisper le wav/ogg/mp3.
                # Evolution retorna base64 do original (ogg/mp3).
                media_info = fetch_media_base64(mid, convert_to_mp4=False) 
                if media_info and media_info.get("base64"):
                    try:
                        raw = base64.b64decode(media_info["base64"])
                        # Salva como ogg (comum no whatsapp)
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".ogg") as tmp:
                            tmp.write(raw)
                            temp_path = tmp.name
                        
                        print(f"  > Transcrevendo áudio...")
                        transc = transcribe_audio(temp_path)
                        conteudo = f"[Áudio Transcrito: {transc}]"
                        os.unlink(temp_path)
                    except Exception as e:
                        conteudo = f"[Erro ao processar áudio]"
                else:
                    conteudo = "[Falha ao baixar áudio]"
            else:
                conteudo = "[Áudio sem ID]"

        else:
            # Tenta pegar texto de qualquer jeito
            conteudo = msg.get("text") or msg.get("body") or f"[Tipo: {msg_type}]"

        # Limpeza básica
        conteudo = str(conteudo).replace("\n", " ")
        linha = f"{dt_iso} {sender}: {conteudo}"
        linhas.append(linha)

    # Garante diretório
    os.makedirs(os.path.dirname(output), exist_ok=True)
    
    with open(output, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    
    typer.echo(f"Concluído! {len(linhas)} mensagens salvas em {output}")


@app.command()
def minutes(
    input_file: str = typer.Argument(MESSAGES_FILE, help="Arquivo de mensagens"),
    output_file: str = typer.Argument(ATA_FILE, help="Arquivo de saída (Markdown)")
):
    """
    Gera ata de reunião a partir do arquivo de mensagens.
    """
    if not os.path.exists(input_file):
        typer.echo(f"Arquivo não encontrado: {input_file}")
        raise typer.Exit(code=1)

    typer.echo("Lendo mensagens...")
    lines = load_lines(input_file)
    
    # --- Resolução de Nomes ---
    typer.echo("Buscando contatos para resolução de nomes...")
    chats = fetch_chats()
    name_map = {}
    for c in chats:
        jid = c.get("id") or c.get("remoteJid")
        if jid:
            user_id = jid.split("@")[0]
            name = c.get("name") or c.get("pushName") or c.get("subject")
            if name:
                name_map[user_id] = name
    
    cleaned_lines = []
    for line in lines:
        # Formato esperado: DATE SENDER: CONTENT
        parts = line.split(" ", 2)
        if len(parts) >= 3:
            date_part = parts[0]
            sender_part = parts[1]
            content_part = parts[2]
            
            sender_clean = sender_part.replace(":", "")
            
            # Substituição "Você"
            if sender_clean == "Você":
                new_sender = "Autor (Filipe Lopes)"
            # Substituição por Mapa (se for número)
            elif sender_clean in name_map:
                new_sender = name_map[sender_clean]
            else:
                new_sender = sender_clean
                
            cleaned_lines.append(f"{date_part} {new_sender}: {content_part}")
        else:
            cleaned_lines.append(line)
            
    content_str = "\n".join(cleaned_lines)
    participantes, intervalo = extract_metadata(cleaned_lines)
    
    typer.echo(f"Gerando ata para {len(lines)} mensagens...")
    typer.echo(f"Participantes identificados: {participantes}")
    typer.echo(f"Intervalo: {intervalo}")

    # Monta o prompt final
    final_prompt = GENERATE_MINUTES.format(
        content=content_str,
        intervalo=intervalo
    )
    
    ata = generate_text(final_prompt)
    
    save_text(ata, output_file)
    typer.echo(f"Ata salva em {output_file}")


@app.command()
def summary(
    input_file: str = typer.Argument(MESSAGES_FILE, help="Arquivo de mensagens"),
    output_file: str = typer.Argument(SUMMARY_FILE, help="Arquivo de saída (TXT)")
):
    """
    Gera resumo para WhatsApp (com emojis) a partir das mensagens.
    """
    if not os.path.exists(input_file):
        typer.echo(f"Arquivo não encontrado: {input_file}")
        raise typer.Exit(code=1)

    typer.echo("Lendo mensagens...")
    lines = load_lines(input_file)
    content_str = "\n".join(lines)
    
    typer.echo("Gerando resumo com emojis...")
    
    participantes, intervalo = extract_metadata(lines)
    
    final_prompt = GENERATE_WHATSAPP_SUMMARY.format(
        content=content_str,
        intervalo=intervalo
    )
    
    resumo = generate_text(final_prompt, max_tokens=512)
    
    save_text(resumo, output_file)
    typer.echo(f"Resumo salvo em {output_file}")


if __name__ == "__main__":
    app()
