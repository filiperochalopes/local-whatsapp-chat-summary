import os
import re

def update_env_file(key: str, value: str, env_path: str = ".env"):
    """
    Atualiza ou adiciona uma chave no arquivo .env preservando comentários.
    """
    if not os.path.exists(env_path):
        print(f"Arquivo {env_path} não encontrado. Criando novo.")
        with open(env_path, "w") as f:
            f.write(f"{key}={value}\n")
        return

    with open(env_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    new_lines = []
    key_found = False
    
    # Regex para encontrar a chave (ex: CHAT_JID=...)
    # Considera espaços antes e depois do igual
    pattern = re.compile(rf"^{key}\s*=")

    for line in lines:
        if pattern.match(line):
            new_lines.append(f"{key}={value}\n")
            key_found = True
        else:
            new_lines.append(line)

    if not key_found:
        # Se não achou, adiciona no final (garantindo quebra de linha antes se preciso)
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines[-1] += "\n"
        new_lines.append(f"{key}={value}\n")

    with open(env_path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)

