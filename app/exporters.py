import os
from typing import List, OrderedDict
from datetime import datetime

def save_text(content: str, filepath: str):
    """Salva string em arquivo."""
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)

def load_text(filepath: str) -> str:
    """Lê string de arquivo."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Arquivo não encontrado: {filepath}")
    with open(filepath, "r", encoding="utf-8") as f:
        return f.read()

def load_lines(filepath: str) -> List[str]:
    """Lê linhas de arquivo, ignorando vazias."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Arquivo não encontrado: {filepath}")
    with open(filepath, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]

def extract_metadata(lines: List[str]):
    """
    Extrai metadados básicos das linhas (participantes, intervalo).
    Retorna tupla (participantes_str, intervalo_str).
    """
    participantes = OrderedDict()
    datas = []
    
    for line in lines:
        # Formato esperado: ISO8601 Sender: Content
        # Ex: 2025-01-01T10:00:00 Felipe: Olá
        parts = line.split(" ", 2)
        if len(parts) >= 2:
            date_str = parts[0]
            datas.append(date_str)
            
            # Tenta extrair sender
            # parts[1] deve ser "Sender:"
            sender_part = parts[1]
            if sender_part.endswith(":"):
                sender = sender_part[:-1]
                participantes[sender] = None
    
    participantes_list = list(participantes.keys())
    participantes_str = ", ".join(participantes_list)
    
    intervalo_str = ""
    if datas:
        # Datas estão em formato ISO8601 (YYYY-MM-DD...)
        try:
            start_iso = datas[0].split("T")[0]
            end_iso = datas[-1].split("T")[0]
            
            d1 = datetime.strptime(start_iso, "%Y-%m-%d")
            d2 = datetime.strptime(end_iso, "%Y-%m-%d")
            
            intervalo_str = f"{d1.strftime('%d/%m/%Y')} a {d2.strftime('%d/%m/%Y')}"
        except Exception:
            # Fallback caso falte algum dado
            intervalo_str = f"{datas[0]} a {datas[-1]}"
        
    return participantes_str, intervalo_str
