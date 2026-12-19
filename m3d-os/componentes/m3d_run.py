#!/usr/bin/env python3
"""Executa um script do OS.m3d.pro carregando variáveis de um arquivo .env (usado pelos serviços em qualquer SO).
Uso: m3d_run.py ARQUIVO.env SCRIPT.py [argumentos...]"""
import os, runpy, sys
env, script, *rest = sys.argv[1:]
for l in open(env, encoding="utf-8"):
    l = l.strip()
    if l and not l.startswith("#") and "=" in l: k, v = l.split("=", 1); os.environ[k] = v
script = os.path.abspath(script); os.chdir(os.path.dirname(script)); sys.path.insert(0, os.path.dirname(script)); sys.argv = [script] + rest
runpy.run_path(script, run_name="__main__")
