import os
import typer
import base64
import tempfile
import json
import mimetypes
from typing import Optional
from datetime import datetime
from pathlib import Path

from app.constants import (
    MESSAGES_START, MESSAGES_END, MESSAGES_FILE, ATA_FILE, SUMMARY_FILE,
    EVOLUTION_INSTANCE, EVOLUTION_TOKEN, EVOLUTION_BASE_URL, CHAT_JID,
    LLM_MAX_TOKENS_MINUTES, LLM_MAX_TOKENS_SUMMARY, ASSETS_DIR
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
from app.media_pipeline import (
    transcribe_audio,
    describe_image,
    generate_text,
    strip_think_blocks,
    extract_pdf_text_with_mistral,
)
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
    limit: int = typer.Option(2000, help="Tamanho do lote por request (paginação)"),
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

    os.makedirs(ASSETS_DIR, exist_ok=True)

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
    poll_catalog = {}
    poll_votes_by_sender = {}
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

        def extract_reaction(m_obj):
            """
            Extrai emoji e metadados da reação em formatos comuns da Evolution/WhatsApp.
            """
            reaction_obj = {}
            if isinstance(m_obj, dict) and isinstance(m_obj.get("reactionMessage"), dict):
                reaction_obj = m_obj.get("reactionMessage", {})
            elif isinstance(msg.get("reactionMessage"), dict):
                reaction_obj = msg.get("reactionMessage", {})

            emoji = (
                reaction_obj.get("text")
                or reaction_obj.get("emoji")
                or reaction_obj.get("reaction")
                or msg.get("reaction")
            )

            target_key = reaction_obj.get("key", {})
            if not isinstance(target_key, dict):
                target_key = {}

            target_id = target_key.get("id") or reaction_obj.get("stanzaId")
            target_participant = (
                target_key.get("participant")
                or target_key.get("participantAlt")
                or target_key.get("remoteJid")
            )
            return emoji, target_id, target_participant

        def media_error_reason(media_info):
            if not isinstance(media_info, dict):
                return None

            parts = []
            status = media_info.get("status_code")
            if status:
                parts.append(f"HTTP {status}")

            for key in ("error", "message", "msg", "detail"):
                value = media_info.get(key)
                if value:
                    parts.append(str(value))
                    break

            response = media_info.get("response")
            if isinstance(response, dict):
                for key in ("error", "message", "msg", "detail"):
                    value = response.get(key)
                    if value:
                        parts.append(str(value))
                        break

            if not parts and isinstance(response, str) and response.strip():
                parts.append(response.strip())

            attempts = media_info.get("attempts")
            if isinstance(attempts, list) and attempts:
                fmt = []
                for att in attempts[:3]:
                    if not isinstance(att, dict):
                        continue
                    variant = att.get("variant") or "?"
                    st = att.get("status_code")
                    pv = att.get("response_preview")
                    if pv:
                        fmt.append(f"{variant}:{st}({pv})")
                    else:
                        fmt.append(f"{variant}:{st}")
                if fmt:
                    parts.append("tentativas=" + " ; ".join(fmt))

            if not parts:
                return None
            return " | ".join(parts)

        def infer_audio_suffix(media_info):
            mimetype = ""
            if isinstance(media_info, dict):
                mimetype = str(media_info.get("mimetype") or "").lower()

            if "mp4" in mimetype or "m4a" in mimetype:
                return ".m4a"
            if "mpeg" in mimetype or "mp3" in mimetype:
                return ".mp3"
            if "wav" in mimetype:
                return ".wav"
            if "ogg" in mimetype or "opus" in mimetype:
                return ".ogg"
            return ".ogg"

        def infer_document_suffix(file_name, mime_type):
            name = str(file_name or "").strip()
            mime = str(mime_type or "").lower()
            if "." in name:
                ext = os.path.splitext(name)[1]
                if ext:
                    return ext
            if "pdf" in mime:
                return ".pdf"
            if "word" in mime or "docx" in mime:
                return ".docx"
            if "msword" in mime or mime.endswith("/doc"):
                return ".doc"
            if "text/plain" in mime:
                return ".txt"
            return ".bin"

        def find_asset_file_for_message(message_id: str, media_kind: str) -> Optional[str]:
            if not message_id:
                return None

            assets_path = Path(ASSETS_DIR)
            if not assets_path.exists() or not assets_path.is_dir():
                return None

            matches = [p for p in assets_path.glob(f"{message_id}.*") if p.is_file()]
            if not matches:
                return None

            priority = {
                "image": [".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"],
                "audio": [".ogg", ".opus", ".mp3", ".wav", ".m4a", ".aac", ".flac"],
                "document": [".pdf", ".docx", ".doc", ".txt", ".rtf", ".odt"],
            }.get(media_kind, [])

            if priority:
                by_ext = {}
                for p in matches:
                    by_ext[p.suffix.lower()] = p
                for ext in priority:
                    if ext in by_ext:
                        return str(by_ext[ext])

            # Se não bater por extensão esperada, usa o primeiro determinístico.
            return str(sorted(matches, key=lambda p: p.name.lower())[0])

        def guess_mime_type(file_path: str) -> str:
            mime, _ = mimetypes.guess_type(file_path)
            return mime or ""

        def as_rel_path(file_path: str) -> str:
            try:
                return os.path.relpath(file_path, os.getcwd())
            except Exception:
                return file_path

        def as_clean_str_list(values):
            items = []
            seen = set()
            for v in values or []:
                if v is None:
                    continue
                s = str(v).strip()
                if not s:
                    continue
                if s not in seen:
                    seen.add(s)
                    items.append(s)
            return items

        def flatten_candidate_strings(obj, max_items=8):
            out = []

            def _visit(x):
                if len(out) >= max_items:
                    return
                if isinstance(x, str):
                    s = x.strip()
                    if s and s not in out:
                        out.append(s)
                    return
                if isinstance(x, list):
                    for it in x:
                        _visit(it)
                        if len(out) >= max_items:
                            return
                    return
                if isinstance(x, dict):
                    preferred_keys = (
                        "selectedDisplayText",
                        "optionName",
                        "name",
                        "text",
                        "value",
                        "option",
                        "title",
                        "label",
                    )
                    for key in preferred_keys:
                        if key in x:
                            _visit(x.get(key))
                    nested_keys = (
                        "selectedOptions",
                        "selectedOption",
                        "options",
                        "values",
                        "vote",
                        "votes",
                        "pollUpdates",
                        "updates",
                        "results",
                        "answers",
                    )
                    for key in nested_keys:
                        if key in x:
                            _visit(x.get(key))

            _visit(obj)
            return out

        def extract_poll_creation_payload(m_obj):
            if isinstance(m_obj, dict):
                for key in ("pollCreationMessageV3", "pollCreationMessageV2", "pollCreationMessage"):
                    p = m_obj.get(key)
                    if isinstance(p, dict):
                        return p
            for key in ("pollCreationMessageV3", "pollCreationMessageV2", "pollCreationMessage"):
                p = msg.get(key)
                if isinstance(p, dict):
                    return p
            return {}

        def extract_poll_update_payload(m_obj):
            if isinstance(m_obj, dict):
                for key in ("pollUpdateMessage", "pollUpdate"):
                    p = m_obj.get(key)
                    if isinstance(p, dict):
                        return p
            for key in ("pollUpdateMessage", "pollUpdate"):
                p = msg.get(key)
                if isinstance(p, dict):
                    return p
            return {}

        def extract_poll_options(creation_obj):
            options = []

            raw_options = (
                creation_obj.get("options")
                or creation_obj.get("values")
                or creation_obj.get("optionList")
                or creation_obj.get("selectableOptions")
            )

            if isinstance(raw_options, list):
                for opt in raw_options:
                    if isinstance(opt, str):
                        options.append(opt)
                    elif isinstance(opt, dict):
                        option_name = (
                            opt.get("optionName")
                            or opt.get("name")
                            or opt.get("text")
                            or opt.get("value")
                            or opt.get("option")
                        )
                        if option_name:
                            options.append(option_name)

            if not options:
                options = flatten_candidate_strings(raw_options, max_items=12)

            return as_clean_str_list(options)

        def extract_poll_selected_options(update_obj):
            candidates = []
            direct_keys = (
                "selectedOptions",
                "selectedOption",
                "selectedDisplayText",
                "options",
                "values",
                "vote",
                "votes",
                "results",
                "updates",
            )
            for key in direct_keys:
                if key in update_obj:
                    candidates.extend(flatten_candidate_strings(update_obj.get(key), max_items=12))

            if not candidates:
                candidates = flatten_candidate_strings(update_obj, max_items=12)

            return as_clean_str_list(candidates)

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

        # Reações (emoji em mensagem específica)
        elif msg_type in ("reactionMessage", "reaction"):
            m = msg.get("message", {})
            emoji, target_id, target_participant = extract_reaction(m)

            if emoji:
                parts = [f"Reação: {emoji}"]
            else:
                parts = ["Reação removida"]

            if target_id:
                parts.append(f"msg:{target_id}")
            if target_participant:
                parts.append(f"em:{target_participant}")

            conteudo = f"[{' | '.join(parts)}]"

        # Enquete (criação)
        elif msg_type in ("pollCreationMessageV3", "pollCreationMessageV2", "pollCreationMessage"):
            m = msg.get("message", {})
            poll_obj = extract_poll_creation_payload(m)

            poll_title = (
                poll_obj.get("name")
                or poll_obj.get("title")
                or poll_obj.get("question")
                or "Enquete sem título"
            )
            selectable_count = poll_obj.get("selectableCount") or poll_obj.get("maxChoices")
            poll_options = extract_poll_options(poll_obj)

            poll_id = msg.get("key", {}).get("id") or msg.get("id")
            if poll_id:
                poll_catalog[poll_id] = {
                    "title": poll_title,
                    "counts": {opt: 0 for opt in poll_options},
                }
                if poll_id not in poll_votes_by_sender:
                    poll_votes_by_sender[poll_id] = {}

            parts = [f"Enquete criada: {poll_title}"]
            if selectable_count:
                parts.append(f"máximo escolhas: {selectable_count}")
            if poll_options:
                parts.append(f"opções: {', '.join(poll_options)}")
            if poll_id:
                parts.append(f"id:{poll_id}")
            conteudo = f"[{' | '.join(parts)}]"

        # Enquete (atualização/voto)
        elif msg_type in ("pollUpdateMessage", "pollUpdate"):
            m = msg.get("message", {})
            update_obj = extract_poll_update_payload(m)

            poll_key = update_obj.get("pollCreationMessageKey", {})
            if not isinstance(poll_key, dict):
                poll_key = {}

            poll_id = (
                poll_key.get("id")
                or update_obj.get("pollMessageId")
                or update_obj.get("stanzaId")
            )

            selected_options = extract_poll_selected_options(update_obj)
            poll_title = (
                poll_catalog.get(poll_id, {}).get("title")
                if poll_id else None
            ) or "enquete"

            # Mantém placar por remetente para ficar legível ao longo do export.
            scoreboard = None
            if poll_id and selected_options:
                catalog = poll_catalog.setdefault(
                    poll_id,
                    {"title": poll_title, "counts": {}},
                )
                votes_for_poll = poll_votes_by_sender.setdefault(poll_id, {})
                prev_options = votes_for_poll.get(sender_id, [])

                for opt in prev_options:
                    if opt in catalog["counts"]:
                        catalog["counts"][opt] = max(0, catalog["counts"][opt] - 1)

                for opt in selected_options:
                    catalog["counts"][opt] = catalog["counts"].get(opt, 0) + 1

                votes_for_poll[sender_id] = selected_options
                non_zero_counts = [
                    f"{opt}={count}" for opt, count in catalog["counts"].items() if count > 0
                ]
                if non_zero_counts:
                    scoreboard = ", ".join(non_zero_counts)

            parts = [f"Atualização de enquete: {poll_title}"]
            if selected_options:
                parts.append(f"voto: {', '.join(selected_options)}")
            else:
                parts.append("voto registrado (opções indisponíveis no payload)")
            if scoreboard:
                parts.append(f"placar parcial: {scoreboard}")
            if poll_id:
                parts.append(f"id:{poll_id}")

            if not selected_options:
                raw_preview = json.dumps(update_obj, ensure_ascii=False, default=str)[:220]
                if raw_preview:
                    parts.append(f"payload:{raw_preview}")

            conteudo = f"[{' | '.join(parts)}]"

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
                media_info = fetch_media_base64(
                    mid,
                    convert_to_mp4=False,
                    message_key=msg.get("key"),
                    message_obj=msg,
                )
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
                        conteudo = caption or f"[Erro ao processar imagem: {str(e)}]"
                else:
                    asset_path = find_asset_file_for_message(mid, "image")
                    if asset_path:
                        print(f"  > Usando fallback local: {as_rel_path(asset_path)}")
                        try:
                            desc = describe_image(asset_path)
                            if caption:
                                conteudo = (
                                    f"{caption} | [Imagem Descrita (assets/{os.path.basename(asset_path)}): {desc}]"
                                )
                            else:
                                conteudo = (
                                    f"[Imagem Descrita (assets/{os.path.basename(asset_path)}): {desc}]"
                                )
                        except Exception as e:
                            reason = media_error_reason(media_info)
                            base_err = f"[Erro ao processar imagem local: {str(e)}]"
                            if reason:
                                conteudo = caption or f"{base_err} [Falha remota: {reason}]"
                            else:
                                conteudo = caption or base_err
                    else:
                        reason = media_error_reason(media_info)
                        if reason:
                            conteudo = caption or f"[Falha ao baixar imagem: {reason}]"
                        else:
                            conteudo = caption or "[Falha ao baixar imagem]"
            else:
                conteudo = caption or "[Imagem sem ID]"

        # Audio
        elif msg_type in ("audioMessage", "voiceMessage", "ptt", "audio"):
            mid = msg.get("key", {}).get("id") or msg.get("id")
            if mid:
                print(f"[{i+1}/{len(msgs)}] Baixando áudio {mid}...")
                media_info = fetch_media_base64(
                    mid,
                    convert_to_mp4=False,
                    message_key=msg.get("key"),
                    message_obj=msg,
                )

                if media_info and media_info.get("base64"):
                    try:
                        raw = base64.b64decode(media_info["base64"])
                        suffix = infer_audio_suffix(media_info)
                        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                            tmp.write(raw)
                            temp_path = tmp.name
                        
                        print(f"  > Transcrevendo áudio...")
                        transc = transcribe_audio(temp_path)
                        conteudo = f"[Áudio Transcrito: {transc}]"
                        os.unlink(temp_path)
                    except Exception as e:
                        conteudo = f"[Erro ao processar áudio: {str(e)}]"
                else:
                    asset_path = find_asset_file_for_message(mid, "audio")
                    if asset_path:
                        print(f"  > Usando fallback local: {as_rel_path(asset_path)}")
                        try:
                            transc = transcribe_audio(asset_path)
                            conteudo = (
                                f"[Áudio Transcrito (assets/{os.path.basename(asset_path)}): {transc}]"
                            )
                        except Exception as e:
                            reason = media_error_reason(media_info)
                            base_err = f"[Erro ao processar áudio local: {str(e)}]"
                            if reason:
                                conteudo = f"{base_err} [Falha remota: {reason}]"
                            else:
                                conteudo = base_err
                    else:
                        reason = media_error_reason(media_info)
                        if reason:
                            conteudo = f"[Falha ao baixar áudio: {reason}]"
                        else:
                            conteudo = "[Falha ao baixar áudio]"
            else:
                conteudo = "[Áudio sem ID]"

        # Document (PDF, DOC, etc)
        elif msg_type in ("documentMessage", "document"):
            m = msg.get("message", {})
            doc_obj = m.get("documentMessage", {}) if isinstance(m, dict) else {}
            caption = doc_obj.get("caption") if isinstance(doc_obj, dict) else None
            file_name = (
                (doc_obj.get("fileName") or doc_obj.get("title") or doc_obj.get("file") or "documento")
                if isinstance(doc_obj, dict)
                else "documento"
            )
            mime_type = (
                (doc_obj.get("mimetype") or doc_obj.get("mimeType") or "")
                if isinstance(doc_obj, dict)
                else ""
            )
            mid = msg.get("key", {}).get("id") or msg.get("id")

            meta_parts = [f"Documento: {file_name}"]
            if mime_type:
                meta_parts.append(f"mimetype:{mime_type}")
            if mid:
                meta_parts.append(f"id:{mid}")

            if not mid:
                doc_text = "[" + " | ".join(meta_parts + ["sem ID"]) + "]"
                conteudo = f"{caption} | {doc_text}" if caption else doc_text
            else:
                print(f"[{i+1}/{len(msgs)}] Baixando documento {mid}...")
                media_info = fetch_media_base64(
                    mid,
                    convert_to_mp4=False,
                    message_key=msg.get("key"),
                    message_obj=msg,
                )

                if media_info and media_info.get("base64"):
                    temp_path = None
                    try:
                        raw = base64.b64decode(media_info["base64"])
                        suffix = infer_document_suffix(file_name, mime_type)
                        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                            tmp.write(raw)
                            temp_path = tmp.name

                        is_pdf = (
                            str(file_name).lower().endswith(".pdf")
                            or "pdf" in str(mime_type).lower()
                            or suffix.lower() == ".pdf"
                        )

                        if is_pdf:
                            print("  > Extraindo texto do PDF via Mistral OCR...")
                            ocr_text = extract_pdf_text_with_mistral(
                                temp_path,
                                mime_type=mime_type or "application/pdf",
                            )
                            doc_text = "[" + " | ".join(meta_parts + [f"OCR: {ocr_text}"]) + "]"
                        else:
                            doc_text = "[" + " | ".join(meta_parts + ["OCR não aplicado (não é PDF)"]) + "]"

                        conteudo = f"{caption} | {doc_text}" if caption else doc_text
                    except Exception as e:
                        doc_text = "[" + " | ".join(meta_parts + [f"Erro ao processar documento: {str(e)}"]) + "]"
                        conteudo = f"{caption} | {doc_text}" if caption else doc_text
                    finally:
                        if temp_path and os.path.exists(temp_path):
                            os.unlink(temp_path)
                else:
                    asset_path = find_asset_file_for_message(mid, "document")
                    if asset_path:
                        print(f"  > Usando fallback local: {as_rel_path(asset_path)}")
                        try:
                            asset_mime = guess_mime_type(asset_path) or mime_type
                            is_pdf = (
                                str(asset_path).lower().endswith(".pdf")
                                or "pdf" in str(asset_mime).lower()
                            )

                            source_info = f"fonte:assets/{os.path.basename(asset_path)}"
                            if is_pdf:
                                print("  > Extraindo texto do PDF via Mistral OCR...")
                                ocr_text = extract_pdf_text_with_mistral(
                                    asset_path,
                                    mime_type=asset_mime or "application/pdf",
                                )
                                doc_text = "[" + " | ".join(meta_parts + [source_info, f"OCR: {ocr_text}"]) + "]"
                            else:
                                doc_text = "[" + " | ".join(
                                    meta_parts + [source_info, "OCR não aplicado (não é PDF)"]
                                ) + "]"
                        except Exception as e:
                            reason = media_error_reason(media_info)
                            base_err = f"Erro ao processar documento local: {str(e)}"
                            if reason:
                                doc_text = "[" + " | ".join(
                                    meta_parts + [base_err, f"Falha remota: {reason}"]
                                ) + "]"
                            else:
                                doc_text = "[" + " | ".join(meta_parts + [base_err]) + "]"
                    else:
                        reason = media_error_reason(media_info)
                        if reason:
                            doc_text = "[" + " | ".join(meta_parts + [f"Falha ao baixar documento: {reason}"]) + "]"
                        else:
                            doc_text = "[" + " | ".join(meta_parts + ["Falha ao baixar documento"]) + "]"
                    conteudo = f"{caption} | {doc_text}" if caption else doc_text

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
