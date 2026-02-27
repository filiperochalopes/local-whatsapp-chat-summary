import os
import subprocess
import json
from typing import Optional

try:
    from mistralai import Mistral
except ImportError:
    Mistral = None

try:
    import datauri
except ImportError:
    datauri = None

try:
    import mlx_whisper
except ImportError:
    mlx_whisper = None

try:
    from mlx_lm import load, generate
    from mlx_lm.sample_utils import make_sampler
except ImportError:
    load = None
    generate = None
    make_sampler = None

from app.constants import (
    WHISPER_MODEL,
    LLM_MODEL_IMAGE,
    LLM_MODEL_TEXT,
    LLM_MAX_TOKENS_IMAGE_DESCRIPTION,
    MISTRAL_API_KEY,
    MISTRAL_OCR_MODEL,
    MISTRAL_OCR_MAX_CHARS,
)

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

def _obj_get(obj, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)

def _extract_mistral_ocr_text(response_obj) -> str:
    parts = []
    pages = _obj_get(response_obj, "pages", []) or []
    if isinstance(pages, list):
        for page in pages:
            markdown = _obj_get(page, "markdown")
            text = _obj_get(page, "text")
            content = markdown or text
            if content:
                parts.append(str(content).strip())

    if not parts:
        fallback = _obj_get(response_obj, "text") or _obj_get(response_obj, "markdown")
        if fallback:
            parts.append(str(fallback).strip())

    joined = "\n\n".join(p for p in parts if p).strip()
    return joined

def extract_pdf_text_with_mistral(file_path: str, mime_type: Optional[str] = None) -> str:
    """
    Executa OCR em PDF usando Mistral OCR.
    Retorna texto extraído (potencialmente truncado) ou mensagem de erro legível.
    """
    if Mistral is None:
        return "[Erro OCR: mistralai não instalado]"
    if not MISTRAL_API_KEY:
        return "[Erro OCR: MISTRAL_API_KEY não configurada]"
    if not os.path.exists(file_path):
        return "[Erro OCR: arquivo não encontrado]"

    file_name = os.path.basename(file_path)
    lower_name = file_name.lower()
    mime = (mime_type or "").lower()
    is_pdf = ("pdf" in mime) or lower_name.endswith(".pdf")
    if not is_pdf:
        return "[OCR não aplicado: documento não é PDF]"

    try:
        client = Mistral(api_key=MISTRAL_API_KEY)
        with open(file_path, "rb") as f:
            uploaded = client.files.upload(
                file={
                    "file_name": file_name,
                    "content": f,
                },
                purpose="ocr",
            )

        upload_id = _obj_get(uploaded, "id")
        if not upload_id:
            return "[Erro OCR: upload sem id retornado]"

        signed = client.files.get_signed_url(file_id=upload_id)
        signed_url = _obj_get(signed, "url")

        if (
            not signed_url
            and datauri is not None
            and hasattr(datauri, "DataURI")
            and hasattr(datauri.DataURI, "make")
        ):
            with open(file_path, "rb") as f:
                b = f.read()
            signed_url = datauri.DataURI.make(
                mimetype=mime_type or "application/pdf",
                charset=None,
                base64=True,
                data=b,
            )

        if not signed_url:
            return "[Erro OCR: não foi possível obter URL do documento]"

        ocr_response = client.ocr.process(
            model=MISTRAL_OCR_MODEL,
            document={
                "type": "document_url",
                "document_url": signed_url,
            },
            include_image_base64=False,
        )

        text = _extract_mistral_ocr_text(ocr_response)
        if not text:
            return "[OCR sem conteúdo legível]"

        clean = " ".join(text.split())
        max_chars = max(500, int(MISTRAL_OCR_MAX_CHARS or 6000))
        if len(clean) > max_chars:
            return clean[:max_chars].rstrip() + "..."
        return clean
    except Exception as e:
        return f"[Erro OCR: {str(e)}]"

def describe_image(image_path: str) -> str:
    """
    Descreve imagem usando mlx_vlm via subprocess (CLI).
    """
    # Prompt fixo para descrição
    prompt = "Descreva esta imagem e o texto nela contido em português."
    
    # Updated command to avoid deprecation warning
    cmd = [
        sys.executable, "-m", "mlx_vlm", "generate",
        "--model", LLM_MODEL_IMAGE,
        "--max-tokens", str(LLM_MAX_TOKENS_IMAGE_DESCRIPTION),
        "--temperature", "0.0",
        "--prompt", prompt,
        "--image", image_path
    ]
    
    try:
        # Capture both stdout and stderr
        result = subprocess.run(cmd, capture_output=True, text=True)
        
        # Check return code first
        if result.returncode != 0:
            err_output = result.stderr
            if "TypeError: argument of type 'NoneType' is not iterable" in err_output:
                print(f"  [Aviso] Falha interna na biblioteca transformers/mlx-vlm. (Erro conhecido)", file=sys.stderr)
                return "[Erro interno de biblioteca na descrição]"
            elif "processor does not have 'chat_template'" in err_output:
                print(f"  [Aviso] Incompatibilidade de versão do processador.", file=sys.stderr)
                return "[Erro de versão de biblioteca]"
            else:
                print(err_output, file=sys.stderr)
                return "[Erro ao descrever imagem]"
        
        # Clean Output Parsing
        raw_output = result.stdout
        
        # 1. Try to extract content between assistant tag and stats separator
        # Pattern: <|im_start|>assistant (content) ==========
        import re
        # Regex for content after assistant header and before the stats separator
        match = re.search(r"<\|im_start\|>assistant\s*(.*?)\s*==========", raw_output, re.DOTALL)
        
        if match:
            clean_text = match.group(1).strip()
            # Remove optional warning lines that might sneak in (like mx.metal...)
            lines = clean_text.split('\n')
            clean_lines = [l for l in lines if "mx.metal" not in l and "deprecated" not in l.lower()]
            return "\n".join(clean_lines).strip()
            
        # 2. Fallback: Split by separator "=========="
        # Structure: [Header/Logs] ========== [Files/Prompt/Content] ========== [Stats]
        parts = raw_output.split("==========")
        if len(parts) >= 3:
            # The content block is usually the one before the stats (last block is stats)
            content_block = parts[-2]
            
            # Remove "Files: ..." and "Prompt: ..." header info from this block
            # This block often starts with:
            # Files: ['...']
            # Prompt: ... <|im_start|>assistant
            
            # We try to split by the assistant tag again within this block
            if "<|im_start|>assistant" in content_block:
                clean_text = content_block.split("<|im_start|>assistant")[-1].strip()
            else:
                # Last resort: just take the block but try to strip common prefixes
                clean_text = content_block.strip()
                # Remove lines starting with "Files:" or "Prompt:"
                lines = clean_text.split('\n')
                clean_lines = [l for l in lines if not l.startswith("Files:") and not l.startswith("Prompt:")]
                clean_text = "\n".join(clean_lines).strip()
                
            return clean_text

        # 3. If parsing fails, return raw but stripped of obvious junk
        return raw_output.replace("Calling `python -m mlx_vlm.generate ...` directly is deprecated.", "").strip()

    except Exception as e:
        print(f"Erro ao executar mlx_vlm: {e}", file=sys.stderr)
        return "[Erro na execução do modelo]"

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
        
        # Cria sampler explicitamente para compatibilidade com versões recentes do mlx-lm
        sampler = None
        if make_sampler:
            sampler = make_sampler(temp=temperature)

        response = generate(
            model,
            tokenizer,
            prompt=chat_prompt,
            max_tokens=max_tokens,
            sampler=sampler,
            verbose=False
        )
        return response
    except Exception as e:
        return f"[Erro na geração de texto: {str(e)}]"

def strip_think_blocks(text: str) -> str:
    """
    Remove blocos <think>...</think> e variantes incompletas.
    """
    if not text:
        return text
    import re
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    if "<think>" in cleaned.lower():
        cleaned = re.sub(r"<think>.*$", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()
