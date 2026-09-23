"""Code quality pass over the deliverable build."""
import ast
import io
import os
import py_compile
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'build_gpt', 'cats'))
issues = []
stats = {'files': 0, 'lines': 0, 'functions': 0, 'classes': 0}

for folder, _, files in os.walk(ROOT):
    if '__pycache__' in folder:
        continue
    for name in sorted(files):
        if not name.endswith('.py'):
            continue
        path = os.path.join(folder, name)
        relative = os.path.relpath(path, ROOT)
        stats['files'] += 1
        try:
            with io.open(path, encoding='utf-8', errors='surrogateescape') as handle:
                text = handle.read()
        except OSError as error:
            issues.append((relative, 'unreadable: %s' % error))
            continue
        stats['lines'] += text.count('\n')

        if text.startswith('\ufeff'):
            issues.append((relative, 'UTF-8 BOM at the start of the file'))
            text = text.lstrip('\ufeff')
        try:
            compile(text, path, "exec")
        except py_compile.PyCompileError as error:
            issues.append((relative, 'SYNTAX: %s' % str(error).splitlines()[-1]))
            continue

        try:
            tree = ast.parse(text)
        except SyntaxError as error:
            issues.append((relative, 'AST: %s' % error))
            continue

        # duplicate definitions inside one module
        seen = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                seen.setdefault(node.name, []).append(node.lineno)
        for symbol, lines in seen.items():
            if len(lines) > 1:
                issues.append((relative, 'duplicate definition %s at %s' % (symbol, lines)))

        stats['functions'] += sum(1 for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        stats['classes'] += sum(1 for node in ast.walk(tree) if isinstance(node, ast.ClassDef))

        # imports that are never mentioned again
        imported = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported[(alias.asname or alias.name).split('.')[0]] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name != '*':
                        imported[alias.asname or alias.name] = node.lineno
        body = re.sub(r'^\s*(import|from)\s+.*$', '', text, flags=re.M)
        for symbol, lineno in imported.items():
            if not re.search(r'\b%s\b' % re.escape(symbol), body):
                issues.append((relative, 'unused import %s (line %d)' % (symbol, lineno)))

        # hygiene
        for number, line in enumerate(text.split('\n'), 1):
            if '\t' in line:
                issues.append((relative, 'tab character (line %d)' % number))
                break
        if re.search(r'^\s*except\s*:', text, re.M):
            issues.append((relative, 'bare except'))
        for word in ('TODO', 'FIXME', 'XXX'):
            found = len(re.findall(r'\b%s\b' % word, text))
            if found:
                issues.append((relative, '%s x%d' % (word, found)))
        long_lines = [n for n, line in enumerate(text.split('\n'), 1) if len(line) > 130]
        if len(long_lines) > 3:
            issues.append((relative, '%d lines over 130 chars' % len(long_lines)))

print('files=%d lines=%d functions=%d classes=%d' % (
    stats['files'], stats['lines'], stats['functions'], stats['classes']))
print('--- issues (%d)' % len(issues))
grouped = {}
for relative, message in issues:
    grouped.setdefault(message.split(' (')[0], []).append(relative)
for message in sorted(grouped, key=lambda key: -len(grouped[key])):
    files = sorted(set(grouped[message]))
    print('   %-46s %s' % (message, ', '.join(files[:6]) + (' ...' if len(files) > 6 else '')))
