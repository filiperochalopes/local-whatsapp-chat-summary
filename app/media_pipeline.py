import os
import subprocess
import json
from typing import Optional

try:
    import mlx_whisper
except ImportError:
    mlx_whisper = None

try:
    from mlx_lm import load, generate
except ImportError:
    load = None
    generate = None

from app.constants import WHISPER_MODEL, LLM_MODEL_IMAGE, LLM_MODEL_TEXT

def transcribe_audio(file_path: str) -> str:
    """
    Transcreve áudio usando mlx_whisper.
    """
    if mlx_whisper is None:
        return "[Erro: mlx_whisper não instalado]"
    
    try:
        # O modelo é carregado automaticamente pelo mlx_whisper na primeira chamada
        # ou podemos passar o path.
        result = mlx_whisper.transcribe(file_path, path_or_hf_repo=WHISPER_MODEL)
        return result.get("text", "").strip()
    except Exception as e:
        return f"[Erro na transcrição: {str(e)}]"

import sys

def describe_image(image_path: str) -> str:
    """
    Descreve imagem usando mlx_vlm via subprocess (CLI).
    """
    # Prompt fixo para descrição
    prompt = "Descreva esta imagem e o texto nela contido em português."
    
    cmd = [
        sys.executable, "-m", "mlx_vlm.generate",
        "--model", LLM_MODEL_IMAGE,
        "--max-tokens", "200",
        "--temperature", "0.0",
        "--prompt", prompt,
        "--image", image_path
    ]
    
    try:
        # Capture output
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        return f"[Erro na descrição da imagem: {e.stderr}]"
    except Exception as e:
        return f"[Erro ao executar mlx_vlm: {str(e)}]"

def generate_text(prompt: str, max_tokens: int = 1024, temperature: float = 0.3) -> str:
    """
    Gera texto usando mlx_lm (para atas e resumos).
    """
    if load is None or generate is None:
        return "[Erro: mlx_lm não instalado]"

    try:
        print(f"Carregando modelo de texto: {LLM_MODEL_TEXT}...")
        model, tokenizer = load(LLM_MODEL_TEXT)
        
        # Formata o prompt como chat se houver template
        if hasattr(tokenizer, "apply_chat_template") and tokenizer.chat_template:
            messages = [{"role": "user", "content": prompt}]
            chat_prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        else:
            chat_prompt = prompt
            
        print("Gerando resposta...")
        response = generate(
            model,
            tokenizer,
            prompt=chat_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            verbose=False
        )
        return response
    except Exception as e:
        return f"[Erro na geração de texto: {str(e)}]"
