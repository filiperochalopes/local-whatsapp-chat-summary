import os
import requests
import json
from datetime import datetime
from dateutil.parser import parse as parse_date
from typing import List, Dict, Optional, Any

from app.constants import EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE, CHAT_JID

def _normalize_local_naive(dt: datetime) -> datetime:
    """
    Normaliza datetime para formato local sem timezone, compatível com fromtimestamp().
    """
    if dt.tzinfo is None:
        return dt
    return dt.astimezone().replace(tzinfo=None)

def _parse_date_range(start_date: str, end_date: str) -> tuple[datetime, datetime]:
    """
    Faz parse do intervalo e trata fim de dia quando a data vem sem horário.
    """
    try:
        start_dt = _normalize_local_naive(parse_date(start_date))
        end_dt = _normalize_local_naive(parse_date(end_date))
    except Exception as e:
        raise ValueError(f"Formato de data inválido: {e}")

    # Se vier apenas YYYY-MM-DD, considera fim do dia inteiro.
    if isinstance(end_date, str) and len(end_date.strip()) == 10:
        end_dt = end_dt.replace(hour=23, minute=59, second=59, microsecond=999999)

    if end_dt < start_dt:
        raise ValueError("Data final não pode ser anterior à data inicial.")

    return start_dt, end_dt

def _extract_messages_payload(api_data: Any) -> tuple[List[Dict[str, Any]], Optional[int]]:
    """
    Extrai lista de mensagens do payload em diferentes formatos da Evolution API.
    Retorna (mensagens, total_registros_se_disponivel).
    """
    raw_messages = api_data.get("messages", []) if isinstance(api_data, dict) else []
    mensagens: List[Dict[str, Any]] = []
    total = None

    if isinstance(raw_messages, dict):
        mensagens = raw_messages.get("records") or raw_messages.get("data") or []
        raw_total = raw_messages.get("total")
        try:
            total = int(raw_total) if raw_total is not None else None
        except Exception:
            total = None
    elif isinstance(raw_messages, list):
        mensagens = raw_messages

    if not mensagens and isinstance(api_data, list):
        mensagens = api_data

    return mensagens, total

def _message_datetime(msg: Dict[str, Any]) -> Optional[datetime]:
    """
    Converte timestamp da mensagem para datetime local (naive).
    """
    ts = msg.get("messageTimestamp") or msg.get("timestamp")
    if not ts:
        return None
    try:
        ts = int(ts)
        if ts > 100000000000:
            return datetime.fromtimestamp(ts / 1000.0)
        return datetime.fromtimestamp(ts)
    except Exception:
        return None

def fetch_messages(start_date: str, end_date: str, limit: int = 2000) -> List[Dict[str, Any]]:
    """
    Busca mensagens de um chat via Evolution API, paginando e filtrando por data.
    O parâmetro `limit` define o tamanho do lote por requisição (offset).
    """
    if not all([EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE, CHAT_JID]):
        raise ValueError("Variáveis de ambiente da Evolution API não estão definidas.")

    start_dt, end_dt = _parse_date_range(start_date, end_date)

    url = f"{EVOLUTION_BASE_URL}/chat/findMessages/{EVOLUTION_INSTANCE}"
    headers = {"Content-Type": "application/json", "apikey": EVOLUTION_TOKEN}

    page_size = max(1, int(limit or 2000))
    page = 1
    max_pages = 500
    seen_message_ids = set()
    consecutive_duplicate_pages = 0
    total_hint = None
    filtered_msgs = []

    print(
        f"Conectando à Evolution API para buscar mensagens entre {start_date} e {end_date}..."
    )

    while page <= max_pages:
        payload = {
            "where": {"key": {"remoteJid": CHAT_JID}},
            # Algumas versões usam page/offset; outras aceitam limit.
            "page": page,
            "offset": page_size,
            "limit": page_size,
        }

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=60)
            resp.raise_for_status()
            api_data = resp.json()
        except Exception as exc:
            print(f"Erro ao buscar mensagens (página {page}): {exc}")
            break

        mensagens, total_from_page = _extract_messages_payload(api_data)
        if total_from_page is not None:
            total_hint = total_from_page

        if not mensagens:
            break

        page_new_ids = 0
        page_datetimes = []
        for msg in mensagens:
            msg_key = msg.get("key", {})
            msg_id = (
                msg_key.get("id")
                if isinstance(msg_key, dict)
                else None
            ) or msg.get("id")

            if msg_id:
                if msg_id in seen_message_ids:
                    continue
                seen_message_ids.add(msg_id)
                page_new_ids += 1
            else:
                # Sem ID não dá para deduplicar com segurança; mantém como novo.
                page_new_ids += 1

            dt = _message_datetime(msg)
            if dt:
                page_datetimes.append(dt)
                if start_dt <= dt <= end_dt:
                    msg["_dt"] = dt
                    filtered_msgs.append(msg)

        if page_new_ids == 0:
            consecutive_duplicate_pages += 1
            # Evita loop infinito quando a API ignora page/offset e repete o mesmo lote.
            if consecutive_duplicate_pages >= 2:
                print(
                    "Aviso: a API retornou páginas duplicadas consecutivas; "
                    "interrompendo paginação."
                )
                break
        else:
            consecutive_duplicate_pages = 0

        # Heurística de parada: quando o lote inteiro já é mais antigo que o início.
        # findMessages costuma vir em ordem decrescente de data.
        if len(page_datetimes) >= 2:
            seems_desc = page_datetimes[0] >= page_datetimes[-1]
            if seems_desc and max(page_datetimes) < start_dt:
                break

        if total_hint is not None and len(seen_message_ids) >= total_hint:
            break

        page += 1
            
    # Ordena por data (opcional, mas bom para garantir ordem cronológica)
    filtered_msgs.sort(key=lambda x: x['_dt'])
    
    return filtered_msgs

def _sanitize_message_key(message_id: str, message_key: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    key = {}
    if isinstance(message_key, dict):
        for field in ("id", "remoteJid", "fromMe", "participant", "participantAlt"):
            value = message_key.get(field)
            if value is not None and value != "":
                key[field] = value

    if "id" not in key:
        key["id"] = message_id
    return key

def _json_safe(value: Any) -> Any:
    """
    Converte estrutura Python para algo serializável em JSON.
    """
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except TypeError:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))

def _sanitize_message_obj(message_obj: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Remove campos internos locais (ex.: _dt) e garante JSON-safe.
    """
    if not isinstance(message_obj, dict):
        return None
    cleaned = {k: v for k, v in message_obj.items() if not str(k).startswith("_")}
    return _json_safe(cleaned)

def _response_preview(data: Any, max_chars: int = 300) -> str:
    if isinstance(data, dict):
        slim = dict(data)
        if "base64" in slim:
            slim["base64"] = f"<base64:{len(str(slim.get('base64') or ''))} chars>"
        text = json.dumps(slim, ensure_ascii=False, default=str)
    elif isinstance(data, list):
        text = json.dumps(data[:3], ensure_ascii=False, default=str)
    else:
        text = str(data)
    return text[:max_chars]

def fetch_media_base64(
    message_id: str,
    convert_to_mp4: bool = False,
    message_key: Optional[Dict[str, Any]] = None,
    message_obj: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Recupera o conteúdo de uma mídia em base64 via Evolution API.
    """
    url = f"{EVOLUTION_BASE_URL}/chat/getBase64FromMediaMessage/{EVOLUTION_INSTANCE}"
    headers = {"Content-Type": "application/json", "apikey": EVOLUTION_TOKEN}
    safe_key = _sanitize_message_key(message_id, message_key)
    safe_message_obj = _sanitize_message_obj(message_obj)

    payload_candidates = [
        ("message.key.id", {"message": {"key": {"id": message_id}}, "convertToMp4": convert_to_mp4}),
        ("message.key.full", {"message": {"key": safe_key}, "convertToMp4": convert_to_mp4}),
    ]
    if isinstance(safe_message_obj, dict):
        payload_candidates.append(
            ("message.full", {"message": safe_message_obj, "convertToMp4": convert_to_mp4})
        )
    else:
        payload_candidates.append(
            ("key.full", {"key": safe_key, "convertToMp4": convert_to_mp4})
        )
    payload_candidates = payload_candidates[:3]
    
    attempts = []
    last_status = None
    last_response = None

    try:
        for variant_name, payload in payload_candidates:
            safe_payload = _json_safe(payload)
            response = requests.post(url, headers=headers, json=safe_payload, timeout=60)
            last_status = response.status_code
            try:
                data = response.json()
            except Exception:
                data = {"raw_response": response.text[:500]}

            attempts.append(
                {
                    "variant": variant_name,
                    "status_code": response.status_code,
                    "response_preview": _response_preview(data),
                }
            )
            last_response = data

            if response.status_code >= 400:
                continue

            if isinstance(data, dict) and data.get("base64"):
                data["_payload_variant"] = variant_name
                data["_attempts"] = attempts
                return data

        err_payload = {
            "status_code": last_status,
            "error": "Erro ao recuperar mídia",
            "response": last_response,
            "attempts": attempts,
        }
        print(
            f"Erro ao recuperar mídia {message_id}: "
            f"HTTP {last_status} (tentativas: {len(attempts)})"
        )
        return err_payload
    except Exception as exc:
        print(f"Erro ao recuperar mídia {message_id}: {exc}")
        return {"error": str(exc), "attempts": attempts}

def fetch_chats() -> List[Dict[str, Any]]:
    """
    Busca todas as conversas (chats individuais e grupos) da instância.
    """
    if not all([EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE]):
        raise ValueError("Variáveis de ambiente da Evolution API incompletas.")

    headers = {"apikey": EVOLUTION_TOKEN, "Content-Type": "application/json"}
    all_chats = []

    # 1. Busca Chats (Individuais e alguns grupos)
    url_chats = f"{EVOLUTION_BASE_URL}/chat/findChats/{EVOLUTION_INSTANCE}"
    print("Buscando lista de conversas...")
    try:
        resp = requests.post(url_chats, headers=headers, json={}, timeout=30)
        # 404/403 não deve parar o processo, apenas logar
        if resp.status_code == 200:
            data = resp.json()
            chats = data if isinstance(data, list) else data.get("chats", [])
            all_chats.extend(chats)
        else:
            print(f"Aviso: findChats retornou {resp.status_code}")
    except Exception as exc:
        print(f"Erro ao buscar chats: {exc}")

    # 2. Busca Grupos especificamente (tenta GET com/sem params e POST, por compatibilidade)
    url_groups = f"{EVOLUTION_BASE_URL}/group/fetchAllGroups/{EVOLUTION_INSTANCE}"
    print("Buscando lista de grupos...")
    try:
        resp_g = requests.get(url_groups, headers=headers, params={"getParticipants": "false"}, timeout=30)
        if resp_g.status_code == 400:
            resp_g = requests.get(url_groups, headers=headers, timeout=30)
        if resp_g.status_code == 400:
            resp_g = requests.post(url_groups, headers=headers, json={}, timeout=30)

        if resp_g.status_code == 200:
            groups = resp_g.json()
            # Normaliza estrutura de grupo para parecer chat
            for g in groups:
                # Grupos tem 'id' como JID e 'subject' como nome
                if "id" in g and "remoteJid" not in g:
                    g["remoteJid"] = g["id"]
                if "subject" in g and "name" not in g:
                    g["name"] = g["subject"]
                
                # Evita duplicatas se já veio no findChats (por ID)
                if not any(c.get("remoteJid") == g.get("id") for c in all_chats):
                    all_chats.append(g)
        else:
            print(f"Aviso: fetchAllGroups retornou {resp_g.status_code}")
    except Exception as exc:
        print(f"Erro ao buscar grupos: {exc}")

    return all_chats

def fetch_contacts() -> List[Dict[str, Any]]:
    """
    Busca contatos da instância (agenda).
    """
    if not all([EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE]):
        raise ValueError("Variáveis de ambiente da Evolution API incompletas.")

    headers = {"apikey": EVOLUTION_TOKEN, "Content-Type": "application/json"}
    url = f"{EVOLUTION_BASE_URL}/chat/findContacts/{EVOLUTION_INSTANCE}"
    print("Buscando lista de contatos...")
    try:
        resp = requests.post(url, headers=headers, json={}, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            # Pode vir como lista direta ou objeto com chave 'contacts'
            if isinstance(data, list):
                return data
            return data.get("contacts", []) or data.get("data", []) or []
        print(f"Aviso: findContacts retornou {resp.status_code}")
    except Exception as exc:
        print(f"Erro ao buscar contatos: {exc}")
    return []

def find_contact(remote_jid: str) -> Optional[Dict[str, Any]]:
    """
    Busca um contato específico usando filtro (útil para resolver LIDs).
    """
    if not all([EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE]):
        raise ValueError("Variáveis de ambiente da Evolution API incompletas.")

    headers = {"apikey": EVOLUTION_TOKEN, "Content-Type": "application/json"}
    url = f"{EVOLUTION_BASE_URL}/chat/findContacts/{EVOLUTION_INSTANCE}"
    
    payload = {"where": {"id": remote_jid}}
    
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            # A API retorna uma lista de contatos que batem com o filtro
            contacts = []
            if isinstance(data, list):
                contacts = data
            else:
                contacts = data.get("contacts", []) or data.get("data", []) or []
            
            if contacts:
                return contacts[0]
            
        elif resp.status_code != 404:
            # 404 apenas significa não encontrado, outros erros valem logar
            print(f"Aviso: find_contact({remote_jid}) retornou {resp.status_code}")
            
    except Exception as exc:
        print(f"Erro ao buscar contato específico: {exc}")
    return None

def fetch_group_participants(group_jid: str) -> List[Dict[str, Any]]:
    """
    Busca participantes de um grupo.
    """
    if not all([EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE]):
        raise ValueError("Variáveis de ambiente da Evolution API incompletas.")

    headers = {"apikey": EVOLUTION_TOKEN, "Content-Type": "application/json"}
    url = f"{EVOLUTION_BASE_URL}/group/participants/{EVOLUTION_INSTANCE}"
    try:
        resp = requests.get(url, headers=headers, params={"groupJid": group_jid}, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                return data
            return data.get("participants", []) or data.get("data", []) or []
        print(f"Aviso: participants retornou {resp.status_code}")
    except Exception as exc:
        print(f"Erro ao buscar participantes: {exc}")
    return []

def fetch_profile(number_or_jid: str) -> Optional[Dict[str, Any]]:
    """
    Busca perfil de um número/JID específico.
    """
    if not all([EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE]):
        raise ValueError("Variáveis de ambiente da Evolution API incompletas.")

    # Garante formato JID se for apenas números
    target = number_or_jid
    if target.isdigit():
        target = f"{target}@s.whatsapp.net"

    headers = {"apikey": EVOLUTION_TOKEN, "Content-Type": "application/json"}
    url = f"{EVOLUTION_BASE_URL}/chat/fetchProfile/{EVOLUTION_INSTANCE}"
    payload = {"number": target}
    
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
        if resp.status_code == 200:
            return resp.json()
        
        # Tratamento específico para número/ID inexistente (retorna 400 + exists:false)
        if resp.status_code == 400:
            try:
                err_data = resp.json()
                # Verifica se a resposta indica que o número não existe
                # Estrutura típica: {"response": {"message": [{"exists": false, ...}]}}
                resp_obj = err_data.get("response", {})
                msgs = resp_obj.get("message", [])
                if isinstance(msgs, list) and msgs:
                    if msgs[0].get("exists") is False:
                        return None # Silencioso, apenas não achou
            except:
                pass # Se falhar ao parsear, cai no log abaixo

        print(f"Aviso: fetchProfile retornou {resp.status_code}")
    except Exception as exc:
        print(f"Erro ao buscar perfil: {exc}")
    return None
