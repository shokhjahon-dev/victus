#!/usr/bin/env python3
"""UserPromptSubmit hook: xabarda video fayl bo'lsa, victus skillini eslatadi."""
import json
import re
import sys

try:
    prompt = json.load(sys.stdin).get("prompt", "")
except Exception:
    sys.exit(0)

if re.search(r"\.(mp4|mov|mkv|webm|avi|m4v|mts|3gp|flv|wmv)\b", prompt, re.IGNORECASE):
    print("Xabarda video fayl bor. `victus` skillini ishga tushiring va videoni "
          "so'rovsiz montaj qiling, agar foydalanuvchi boshqa narsa so'ramagan bo'lsa.")
