import os
import typer
import base64
import tempfile
from typing import Optional
from datetime import datetime

from app.constants import (
    MESSAGES_START, MESSAGES_END, MESSAGES_FILE, ATA_FILE, SUMMARY_FILE,
    EVOLUTION_INSTANCE, EVOLUTION_TOKEN, EVOLUTION_BASE_URL, CHAT_JID,
    LLM_MAX_TOKENS_MINUTES, LLM_MAX_TOKENS_SUMMARY
)
from app.evolution_client import (
    fetch_messages,
    fetch_media_base64,
    fetch_chats,
    fetch_contacts,
    fetch_group_participants,
    fetch_profile,
    find_contact,
)
from app.media_pipeline import transcribe_audio, describe_image, generate_text, strip_think_blocks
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
    typer.echo(f"Buscando mensagens de {start} a {end}...")
    msgs = fetch_messages(start, end, limit)
    
    if not msgs:
        typer.echo("Nenhuma mensagem encontrada no período.")
        return

    name_map = {}
    profile_cache = {}
    # --- Resolução de Nomes ---
    def iter_user_ids(raw: str):
        if not raw:
            return []
        base = raw.split("@")[0]
        ids = [base]
        if ":" in base:
            prefix = base.split(":")[0]
            if prefix and prefix not in ids:
                ids.append(prefix)
        return ids

    def add_name_from_raw(raw: str, name: str):
        if not raw or not name:
            return
        for user_id in iter_user_ids(raw):
            if user_id and user_id not in name_map:
                name_map[user_id] = name

    typer.echo("Buscando contatos para resolução de nomes...")
    contacts = fetch_contacts()
    for c in contacts:
        jid = c.get("id") or c.get("remoteJid") or c.get("jid")
        name = c.get("name") or c.get("pushName") or c.get("notify") or c.get("displayName")
        if jid:
            add_name_from_raw(jid, name)
        lid = c.get("lid")
        if lid:
            add_name_from_raw(str(lid), name)

    # Fallback: chats e grupos
    chats = fetch_chats()
    for c in chats:
        jid = c.get("id") or c.get("remoteJid")
        name = c.get("name") or c.get("pushName") or c.get("subject")
        if jid:
            add_name_from_raw(jid, name)

    if "@g.us" in CHAT_JID:
        typer.echo("Buscando participantes do grupo...")
        participants = fetch_group_participants(CHAT_JID)
        for p in participants:
            pid = p.get("id") or p.get("jid") or p.get("participant")
            pname = p.get("name") or p.get("pushName") or p.get("notify")
            if pid:
                add_name_from_raw(pid, pname)

    def fetch_profile_name(raw: str):
        if not raw:
            return None
        if raw in profile_cache:
            return profile_cache[raw]
        # Tenta com o raw completo (se tiver domínio) e com o número puro
        candidates = [raw]
        if "@" in raw:
            candidates.append(raw.split("@")[0])
        else:
            candidates.append(f"{raw}@s.whatsapp.net")
        for candidate in candidates:
            prof = fetch_profile(candidate)
            if isinstance(prof, dict):
                prof_name = (
                    prof.get("name")
                    or prof.get("pushName")
                    or prof.get("notify")
                    or prof.get("displayName")
                    or prof.get("verifiedName")
                    or prof.get("businessName")
                )
                if prof_name:
                    profile_cache[raw] = prof_name
                    return prof_name
        profile_cache[raw] = None
        return None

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

        # --- Identificação do Remetente ---
        key = msg.get("key", {})
        from_me = key.get("fromMe")
        push_name = msg.get("pushName")
        
        # Tenta extrair o ID do remetente de vários campos
        raw_sender = key.get("participantAlt") or key.get("participant") or msg.get("participant") or key.get("remoteJid") or ""
        sender_id = raw_sender.split("@")[0] if "@" in raw_sender else raw_sender
        
        # Heurística: se o ID extraído é de um grupo (contém '-') e o pushName parece um número,
        # o pushName é provavelmente o remetente real (comportamento observado em alguns dumps)
        if "-" in sender_id and push_name and push_name.isdigit():
            sender_id = push_name
            push_name = None # Limpa para não repetir no parênteses se não resolver nome

        if from_me:
            sender_display = "Você"
        else:
            # Prioridade de Nome: 1. Agenda (name_map) | 2. Apelido (push_name)
            contact_name = None
            raw_candidates = [
                key.get("participantAlt"),
                key.get("participant"),
                msg.get("participant"),
                key.get("remoteJid"),
            ]
            for raw in raw_candidates:
                if not raw:
                    continue
                for cid in iter_user_ids(raw):
                    if cid in name_map:
                        contact_name = name_map[cid]
                        break
                if contact_name:
                    break

            # Último fallback: tenta resolver usando o sender_id direto
            if not contact_name and sender_id in name_map:
                contact_name = name_map.get(sender_id)

            if contact_name:
                sender_display = contact_name
            elif push_name and push_name not in ("Você", sender_id):
                sender_display = push_name
            else:
                prof_name = fetch_profile_name(raw_sender)
                sender_display = prof_name or sender_id

        # Content Logic
        msg_type = msg.get("messageType") or msg.get("type")
        conteudo = ""
        
        # Helper interno para extrair texto de estrutura de mensagem
        def extract_text(m_obj):
            return (
                m_obj.get("conversation") or 
                m_obj.get("extendedTextMessage", {}).get("text") or
                m_obj.get("text") or 
                m_obj.get("body") or
                ""
            )

        # Text & Links
        if msg_type in ("conversation", "extendedTextMessage", "text", "chat"):
            # Tenta pegar de vários lugares
            m = msg.get("message", {})
            
            # Prioridade 1: Texto direto
            conteudo = extract_text(m)
            
            # Prioridade 2: Metadados de Link (Youtube etc)
            if not conteudo or msg_type == "extendedTextMessage":
                ext = m.get("extendedTextMessage", {})
                matched = ext.get("matchedText")
                url = ext.get("canonicalUrl")
                title = ext.get("title")
                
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
            
            # Tipo 14 = EDIT_MESSAGE
            if ptype == 14: 
                edited = proto.get("editedMessage")
                if edited:
                    # Recursivamente extrai o texto da mensagem editada
                    new_text = extract_text(edited)
                    if new_text:
                        conteudo = new_text
                    elif "imageMessage" in edited:
                        img = edited.get("imageMessage", {})
                        thumb_b64 = img.get("jpegThumbnail")
                        caption = img.get("caption") if isinstance(img, dict) else None
                        if thumb_b64:
                            try:
                                raw = base64.b64decode(thumb_b64) if isinstance(thumb_b64, str) else thumb_b64
                                with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
                                    tmp.write(raw)
                                    temp_path = tmp.name
                                desc = describe_image(temp_path)
                                if caption:
                                    conteudo = f"{caption} | [Imagem Descrita: {desc}]"
                                else:
                                    conteudo = f"[Imagem Descrita: {desc}]"
                                os.unlink(temp_path)
                            except Exception:
                                conteudo = caption or "[Imagem]"
                        else:
                            conteudo = caption or "[Imagem]"
                    else:
                        conteudo = "[Conteúdo não disponível]"
                else:
                    conteudo = "[Conteúdo não disponível]"
            else:
                # Mapeamento básico de tipos comuns se possível, ou usa o raw
                conteudo = f"[Protocolo: {ptype}]"

        # Image
        elif msg_type in ("imageMessage", "stickerMessage", "image"):
            m = msg.get("message", {})
            img_obj = m.get("imageMessage", {}) if isinstance(m, dict) else {}
            caption = img_obj.get("caption") if isinstance(img_obj, dict) else None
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
                        if caption:
                            conteudo = f"{caption} | [Imagem Descrita: {desc}]"
                        else:
                            conteudo = f"[Imagem Descrita: {desc}]"
                        os.unlink(temp_path)
                    except Exception as e:
                        conteudo = caption or "[Erro ao processar imagem]" # Detalhe no terminal via stderr
                else:
                    conteudo = caption or "[Falha ao baixar imagem]"
            else:
                conteudo = caption or "[Imagem sem ID]"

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
        linha = f"{dt_iso} {sender_display}: {conteudo}"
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
    contacts = fetch_contacts()
    name_map = {}
    
    # 1. Mapeia Chats (Conversas ativas)
    for c in chats:
        jid = c.get("id") or c.get("remoteJid")
        if jid:
            user_id = jid.split("@")[0]
            name = c.get("name") or c.get("pushName") or c.get("subject")
            if name:
                name_map[user_id] = name

    # 2. Mapeia Contatos (Agenda)
    for c in contacts:
        jid = c.get("id") or c.get("remoteJid") or c.get("jid")
        number = c.get("number") or c.get("phone") or c.get("id")
        lid = c.get("lid")
        name = c.get("name") or c.get("pushName") or c.get("shortName") or c.get("notify")
        if name:
            if jid:
                name_map[jid.split("@")[0]] = name
            if number:
                name_map[str(number)] = name
            if lid:
                name_map[str(lid).split("@")[0]] = name

    # 3. Se for grupo, busca participantes
    if "@g.us" in CHAT_JID:
        typer.echo("Buscando participantes do grupo...")
        participants = fetch_group_participants(CHAT_JID)
        for p in participants:
            pid = p.get("id") or p.get("jid") or p.get("participant")
            if pid:
                # Tenta pegar o nome mais "humano" possível
                pname = p.get("name") or p.get("notify") or p.get("pushName")
                if pname:
                    user_id = pid.split("@")[0]
                    # Só sobrescreve se ainda não tiver mapeado (Agenda tem prioridade)
                    if user_id not in name_map:
                        name_map[user_id] = pname

    # 4. Varredura prévia nas linhas para encontrar números não resolvidos
    missing_senders = set()
    for line in lines:
        parts = line.split(" ", 1)
        if len(parts) == 2:
            rest = parts[1]
            sender_part, sep, _ = rest.partition(":")
            if sep:
                sender_clean = sender_part.strip()
                # Se for digitos (provável ID/LID) e não estiver no mapa, nem for "Você"
                if sender_clean.isdigit() and sender_clean not in name_map and sender_clean != "Você":
                    missing_senders.add(sender_clean)

    # 5. Tenta resolver via find_contact (para LIDs) ou fetch_profile
    if missing_senders:
        typer.echo(f"Tentando resolver {len(missing_senders)} nomes desconhecidos...")
        for ms in missing_senders:
            resolved_name = None
            
            # Estratégia A: find_contact com sufixo @lid
            if len(ms) > 13: 
                lid_full = f"{ms}@lid"
                lid_contact = find_contact(lid_full)
                if lid_contact:
                    # Tenta extrair nome do contato retornado
                    resolved_name = (
                        lid_contact.get("name") or 
                        lid_contact.get("pushName") or 
                        lid_contact.get("notify")
                    )
                    
                    if not resolved_name:
                        real_jid = lid_contact.get("id") or lid_contact.get("remoteJid")
                        if real_jid:
                            real_user_id = real_jid.split("@")[0]
                            if real_user_id in name_map:
                                resolved_name = name_map[real_user_id]
                            elif not resolved_name:
                                resolved_name = real_user_id
            
                # Estratégia B: fetch_profile com sufixo @lid (para obter WUID/Telefone Real)
                if not resolved_name:
                    lid_prof = fetch_profile(lid_full)
                    if isinstance(lid_prof, dict):
                        # Pega o JID real (WUID)
                        real_jid = lid_prof.get("wuid") # Ex: 5575...@s.whatsapp.net
                        if real_jid:
                            real_user_id = real_jid.split("@")[0]
                            # 1. Verifica se esse número real tem nome na agenda
                            if real_user_id in name_map:
                                resolved_name = name_map[real_user_id]
                            
                            # 2. Se não estiver na agenda, tenta buscar o perfil do número real
                            if not resolved_name:
                                real_prof = fetch_profile(real_user_id)
                                if isinstance(real_prof, dict):
                                    resolved_name = (
                                        real_prof.get("name") or 
                                        real_prof.get("pushName") or 
                                        real_prof.get("notify")
                                    )
                            
                            # 3. Fallback para o próprio número (melhor que LID)
                            if not resolved_name:
                                resolved_name = real_user_id

            # Estratégia C: fetch_profile padrão (tenta achar nome público)
            if not resolved_name:
                prof = fetch_profile(ms)
                if isinstance(prof, dict):
                    resolved_name = (
                        prof.get("name")
                        or prof.get("pushName")
                        or prof.get("notify")
                        or prof.get("displayName")
                        or prof.get("verifiedName")
                    )

            if resolved_name:
                name_map[ms] = resolved_name

    cleaned_lines = []
    for line in lines:
        # Formato esperado: DATE SENDER: CONTENT
        parts = line.split(" ", 1)
        if len(parts) == 2:
            date_part = parts[0]
            rest = parts[1]
            sender_part, sep, content_part = rest.partition(":")
            if not sep:
                cleaned_lines.append(line)
                continue

            sender_clean = sender_part.strip()
            
            # Substituição "Você"
            if sender_clean == "Você":
                new_sender = "Autor (Filipe Lopes)"
            # Substituição por Mapa (se for número)
            elif sender_clean in name_map:
                new_sender = name_map[sender_clean]
            else:
                new_sender = sender_clean
                
            cleaned_lines.append(f"{date_part} {new_sender}: {content_part.strip()}")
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
    
    ata = generate_text(final_prompt, max_tokens=LLM_MAX_TOKENS_MINUTES)
    ata = strip_think_blocks(ata)
    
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
    
    resumo = generate_text(final_prompt, max_tokens=LLM_MAX_TOKENS_SUMMARY)
    resumo = strip_think_blocks(resumo)
    
    save_text(resumo, output_file)
    typer.echo(f"Resumo salvo em {output_file}")


if __name__ == "__main__":
    app()
