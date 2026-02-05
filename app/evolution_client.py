import os
import requests
import json
from datetime import datetime
from dateutil.parser import parse as parse_date
from typing import List, Dict, Optional, Any

from app.constants import EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE, CHAT_JID

def fetch_messages(start_date: str, end_date: str, limit: int = 2000) -> List[Dict[str, Any]]:
    """
    Busca mensagens de um chat via Evolution API, filtrando por data.
    """
    if not all([EVOLUTION_BASE_URL, EVOLUTION_TOKEN, EVOLUTION_INSTANCE, CHAT_JID]):
        raise ValueError("Variáveis de ambiente da Evolution API não estão definidas.")

    try:
        start_dt = parse_date(start_date)
        end_dt = parse_date(end_date)
    except Exception as e:
        raise ValueError(f"Formato de data inválido: {e}")

    url = f"{EVOLUTION_BASE_URL}/chat/findMessages/{EVOLUTION_INSTANCE}"
    payload = {
        "where": {"key": {"remoteJid": CHAT_JID}},
        "limit": limit,
    }
    headers = {"Content-Type": "application/json", "apikey": EVOLUTION_TOKEN}
    
    print(f"Conectando à Evolution API para buscar mensagens entre {start_date} e {end_date}...")
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        api_data = resp.json()
    except Exception as exc:
        print(f"Erro ao buscar mensagens: {exc}")
        return []

    # O campo 'messages' pode vir como uma lista direta ou um objeto paginado
    # Estrutura paginada observada: {'messages': {'total': 1, 'records': [...]}}
    raw_messages = api_data.get("messages", [])
    mensagens = []

    if isinstance(raw_messages, dict):
        # Se for dict, tenta pegar 'records' (paginação) ou 'data'
        mensagens = raw_messages.get("records") or raw_messages.get("data") or []
    elif isinstance(raw_messages, list):
        # Se já for lista, usa direto
        mensagens = raw_messages
    
    # Fallback: se não encontrou nada em 'messages', verifica se o root já é lista
    if not mensagens and isinstance(api_data, list):
        mensagens = api_data
    
    filtered_msgs = []
    
    # Processa mensagens para filtrar por data
    # Evolution retorna timestamp em segundos ou milissegundos dependendo da versão
    # Assume-se milissegundos se for muito grande, ou segundos.
    # O código original assume milissegundos: ts / 1000.0
    
    for msg in mensagens:
        ts = msg.get("messageTimestamp") or msg.get("timestamp")
        if not ts:
            continue
            
        try:
            ts = int(ts)
            # Heurística simples: se > 10^11, é ms. Senão, é s.
            if ts > 100000000000: 
                dt = datetime.fromtimestamp(ts / 1000.0)
            else:
                dt = datetime.fromtimestamp(ts)
                
            if start_dt <= dt <= end_dt:
                # Adiciona objeto datetime para facilitar ordenação se necessário
                msg['_dt'] = dt
                filtered_msgs.append(msg)
        except Exception:
            continue
            
    # Ordena por data (opcional, mas bom para garantir ordem cronológica)
    filtered_msgs.sort(key=lambda x: x['_dt'])
    
    return filtered_msgs

def fetch_media_base64(message_id: str, convert_to_mp4: bool = False) -> Optional[Dict[str, Any]]:
    """
    Recupera o conteúdo de uma mídia em base64 via Evolution API.
    """
    url = f"{EVOLUTION_BASE_URL}/chat/getBase64FromMediaMessage/{EVOLUTION_INSTANCE}"
    payload = {
        "message": {"key": {"id": message_id}},
        "convertToMp4": convert_to_mp4,
    }
    headers = {"Content-Type": "application/json", "apikey": EVOLUTION_TOKEN}
    
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        return response.json()  # espera campos 'base64' e 'mimetype'
    except Exception as exc:
        print(f"Erro ao recuperar mídia {message_id}: {exc}")
        return None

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
