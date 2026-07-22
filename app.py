from flask import Flask, request, jsonify, send_file, render_template_string
from flask_cors import CORS
from PIL import Image
import base64
import os
import cv2
import numpy as np
import threading
import uuid
import time
import tempfile
import re
import xml.etree.ElementTree as ET
import ezdxf
import vtracer

app = Flask(__name__)
CORS(app)

JOBS = {}

def parse_svg_to_dxf(svg_content):
    """Converte caminhos SVG para arquivo DXF compatível com CAD/CNC."""
    doc = ezdxf.new('R2010')
    msp = doc.modelspace()

    # Extrai todos os caminhos d="..."
    paths = re.findall(r'd="([^"]+)"', svg_content)
    
    for path_data in paths:
        tokens = re.findall(r'([a-zA-Z])|([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)', path_data)
        
        commands = []
        current_cmd = None
        current_args = []
        
        for cmd_letter, num in tokens:
            if cmd_letter:
                if current_cmd:
                    commands.append((current_cmd, current_args))
                current_cmd = cmd_letter
                current_args = []
            elif num != '':
                current_args.append(float(num))
        if current_cmd:
            commands.append((current_cmd, current_args))

        curr_x, curr_y = 0.0, 0.0
        start_x, start_y = 0.0, 0.0
        points = []

        for cmd, args in commands:
            cmd_upper = cmd.upper()
            is_relative = cmd.islower()

            if cmd_upper == 'M':
                for i in range(0, len(args), 2):
                    if i + 1 < len(args):
                        x = args[i] + (curr_x if is_relative else 0)
                        y = -args[i+1] + (curr_y if is_relative else 0)
                        if i == 0:
                            if len(points) > 1:
                                msp.add_lwpolyline(points)
                            curr_x, curr_y = x, y
                            start_x, start_y = x, y
                            points = [(curr_x, curr_y)]
                        else:
                            curr_x, curr_y = x, y
                            points.append((curr_x, curr_y))
            elif cmd_upper == 'L':
                for i in range(0, len(args), 2):
                    if i + 1 < len(args):
                        curr_x = args[i] + (curr_x if is_relative else 0)
                        curr_y = -args[i+1] + (curr_y if is_relative else 0)
                        points.append((curr_x, curr_y))
            elif cmd_upper == 'H':
                for arg in args:
                    curr_x = arg + (curr_x if is_relative else 0)
                    points.append((curr_x, curr_y))
            elif cmd_upper == 'V':
                for arg in args:
                    curr_y = -arg + (curr_y if is_relative else 0)
                    points.append((curr_x, curr_y))
            elif cmd_upper == 'C':  # Curva Bezier Cúbica (10 passos de amostragem)
                for i in range(0, len(args), 6):
                    if i + 5 < len(args):
                        x1 = args[i] + (curr_x if is_relative else 0)
                        y1 = -args[i+1] + (curr_y if is_relative else 0)
                        x2 = args[i+2] + (curr_x if is_relative else 0)
                        y2 = -args[i+3] + (curr_y if is_relative else 0)
                        x3 = args[i+4] + (curr_x if is_relative else 0)
                        y3 = -args[i+5] + (curr_y if is_relative else 0)

                        p0 = (curr_x, curr_y)
                        p1 = (x1, y1)
                        p2 = (x2, y2)
                        p3 = (x3, y3)

                        for t_step in range(1, 11):
                            t = t_step / 10.0
                            bx = (1-t)**3 * p0[0] + 3*(1-t)**2 * t * p1[0] + 3*(1-t) * t**2 * p2[0] + t**3 * p3[0]
                            by = (1-t)**3 * p0[1] + 3*(1-t)**2 * t * p1[1] + 3*(1-t) * t**2 * p2[1] + t**3 * p3[1]
                            points.append((bx, by))

                        curr_x, curr_y = x3, y3
            elif cmd_upper == 'Q':  # Curva Bezier Quadrática
                for i in range(0, len(args), 4):
                    if i + 3 < len(args):
                        x1 = args[i] + (curr_x if is_relative else 0)
                        y1 = -args[i+1] + (curr_y if is_relative else 0)
                        x2 = args[i+2] + (curr_x if is_relative else 0)
                        y2 = -args[i+3] + (curr_y if is_relative else 0)

                        p0 = (curr_x, curr_y)
                        p1 = (x1, y1)
                        p2 = (x2, y2)

                        for t_step in range(1, 11):
                            t = t_step / 10.0
                            bx = (1-t)**2 * p0[0] + 2*(1-t) * t * p1[0] + t**2 * p2[0]
                            by = (1-t)**2 * p0[1] + 2*(1-t) * t * p1[1] + t**2 * p2[1]
                            points.append((bx, by))

                        curr_x, curr_y = x2, y2
            elif cmd_upper == 'Z':
                points.append((start_x, start_y))
                curr_x, curr_y = start_x, start_y

        if len(points) > 1:
            msp.add_lwpolyline(points)

    return doc

def analyze_svg(svg_content):
    """Calcula estatísticas avançadas do arquivo SVG vetorizado."""
    paths = re.findall(r'<path[^>]*>', svg_content)
    path_count = len(paths)
    
    d_attrs = re.findall(r'd="([^"]+)"', svg_content)
    node_count = 0
    for d in d_attrs:
        coords = re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?', d)
        node_count += len(coords) // 2
        
    colors = set(re.findall(r'fill="([^"]+)"', svg_content)) | set(re.findall(r'stroke="([^"]+)"', svg_content))
    colors.discard('none')
    
    size_kb = len(svg_content.encode('utf-8')) / 1024.0
    
    return {
        'pathCount': path_count,
        'nodeCount': node_count,
        'colorCount': max(1, len(colors)),
        'sizeKb': round(size_kb, 1)
    }

HTML_TEMPLATE = '''
<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Vetorizador AI & HD Vector Studio Pro</title>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">
    <style>
        :root {
            --primary: #10b981;
            --primary-glow: rgba(16, 185, 129, 0.35);
            --accent: #6366f1;
            --bg: #090d16;
            --card: #131b2e;
            --card-border: #1e293b;
            --sidebar-bg: #0e1526;
            --text: #f8fafc;
            --text-muted: #94a3b8;
        }

        * { margin: 0; padding: 0; box-sizing: border-box; }

        body {
            font-family: 'Plus Jakarta Sans', sans-serif;
            background: var(--bg);
            color: var(--text);
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            overflow-x: hidden;
        }

        header {
            background: rgba(14, 21, 38, 0.8);
            backdrop-filter: blur(12px);
            border-bottom: 1px solid var(--card-border);
            padding: 12px 24px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            position: sticky;
            top: 0;
            z-index: 100;
        }

        .brand {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .brand-logo {
            width: 38px;
            height: 38px;
            background: linear-gradient(135deg, #10b981, #6366f1);
            border-radius: 10px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: 800;
            font-size: 1.2rem;
            color: white;
            box-shadow: 0 0 15px var(--primary-glow);
        }
        .brand-title {
            font-size: 1.2rem;
            font-weight: 800;
            background: linear-gradient(90deg, #34d399, #818cf8);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .brand-badge {
            font-size: 0.7rem;
            background: rgba(16, 185, 129, 0.15);
            color: #34d399;
            border: 1px solid rgba(16, 185, 129, 0.4);
            padding: 3px 8px;
            border-radius: 6px;
            font-weight: 700;
            text-transform: uppercase;
        }

        .container {
            display: grid;
            grid-template-columns: 380px 1fr;
            gap: 20px;
            padding: 20px;
            height: calc(100vh - 65px);
            max-width: 1800px;
            margin: 0 auto;
            width: 100%;
        }

        .sidebar {
            background: var(--sidebar-bg);
            border: 1px solid var(--card-border);
            border-radius: 16px;
            padding: 20px;
            display: flex;
            flex-direction: column;
            gap: 16px;
            overflow-y: auto;
        }

        /* Preset Cards */
        .presets-title {
            font-size: 0.8rem;
            font-weight: 700;
            color: var(--text-muted);
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 8px;
        }
        .preset-grid {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 8px;
        }
        .preset-card {
            background: #182238;
            border: 1px solid #26334d;
            border-radius: 10px;
            padding: 10px;
            cursor: pointer;
            transition: all 0.2s ease;
            text-align: center;
        }
        .preset-card:hover {
            border-color: var(--primary);
            background: #1e2c47;
        }
        .preset-card.active {
            border-color: var(--primary);
            background: rgba(16, 185, 129, 0.15);
            box-shadow: 0 0 12px var(--primary-glow);
        }
        .preset-icon { font-size: 1.3rem; margin-bottom: 4px; }
        .preset-name { font-size: 0.8rem; font-weight: 700; color: #fff; }
        .preset-desc { font-size: 0.68rem; color: var(--text-muted); margin-top: 2px; }

        .upload-zone {
            border: 2px dashed #334155;
            border-radius: 12px;
            padding: 20px;
            text-align: center;
            cursor: pointer;
            background: rgba(30, 41, 59, 0.3);
            transition: all 0.2s;
        }
        .upload-zone:hover {
            border-color: var(--primary);
            background: rgba(16, 185, 129, 0.05);
        }

        .section-header {
            font-size: 0.85rem;
            font-weight: 700;
            color: #34d399;
            margin-top: 8px;
            display: flex;
            align-items: center;
            gap: 6px;
        }

        .control-group {
            display: flex;
            flex-direction: column;
            gap: 6px;
        }
        .control-group label {
            display: flex;
            justify-content: space-between;
            font-size: 0.8rem;
            color: var(--text-muted);
            font-weight: 600;
        }
        .val-badge {
            color: #34d399;
            font-weight: 700;
        }

        select, input[type="range"] {
            width: 100%;
            background: #182238;
            border: 1px solid #26334d;
            border-radius: 8px;
            color: white;
            padding: 6px 10px;
            font-size: 0.85rem;
            accent-color: var(--primary);
        }

        .btn-group {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 8px;
        }
        .toggle-btn {
            background: #182238;
            border: 1px solid #26334d;
            padding: 8px;
            border-radius: 8px;
            color: var(--text-muted);
            cursor: pointer;
            font-size: 0.78rem;
            font-weight: 600;
            text-align: center;
            transition: 0.2s;
        }
        .toggle-btn.active {
            background: rgba(16, 185, 129, 0.2);
            border-color: var(--primary);
            color: white;
        }

        .switch-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 0.8rem;
            color: var(--text-muted);
            font-weight: 600;
        }
        .switch { position: relative; display: inline-block; width: 38px; height: 20px; }
        .switch input { opacity: 0; width: 0; height: 0; }
        .slider { position: absolute; cursor: pointer; top: 0; left: 0; right: 0; bottom: 0; background-color: #334155; transition: .3s; border-radius: 20px; }
        .slider:before { position: absolute; content: ""; height: 14px; width: 14px; left: 3px; bottom: 3px; background-color: white; transition: .3s; border-radius: 50%; }
        input:checked + .slider { background-color: var(--primary); }
        input:checked + .slider:before { transform: translateX(18px); }

        .btn-primary {
            background: linear-gradient(135deg, #10b981, #059669);
            color: white;
            border: none;
            padding: 14px;
            border-radius: 12px;
            font-weight: 700;
            font-size: 1rem;
            cursor: pointer;
            transition: all 0.2s;
            box-shadow: 0 4px 15px var(--primary-glow);
            margin-top: 10px;
        }
        .btn-primary:hover:not(:disabled) {
            transform: translateY(-2px);
            box-shadow: 0 6px 20px var(--primary-glow);
        }
        .btn-primary:disabled { opacity: 0.5; cursor: not-allowed; box-shadow: none; }

        .download-grid {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 8px;
            margin-top: auto;
        }
        .btn-dl {
            background: #182238;
            border: 1px solid #26334d;
            color: var(--text);
            padding: 10px;
            border-radius: 8px;
            font-size: 0.78rem;
            font-weight: 600;
            cursor: pointer;
            transition: 0.2s;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 5px;
        }
        .btn-dl:hover:not(:disabled) { border-color: var(--primary); color: var(--primary); background: rgba(16, 185, 129, 0.1); }
        .btn-dl:disabled { opacity: 0.3; cursor: not-allowed; }

        /* Main Workspace & Preview */
        .main-area {
            background: var(--card);
            border: 1px solid var(--card-border);
            border-radius: 16px;
            display: flex;
            flex-direction: column;
            position: relative;
            overflow: hidden;
        }

        .stats-bar {
            background: rgba(14, 21, 38, 0.9);
            border-bottom: 1px solid var(--card-border);
            padding: 10px 20px;
            display: flex;
            gap: 20px;
            align-items: center;
            overflow-x: auto;
        }
        .stat-item {
            display: flex;
            align-items: center;
            gap: 8px;
            font-size: 0.8rem;
        }
        .stat-val { font-weight: 800; color: #34d399; }
        .stat-lbl { color: var(--text-muted); }

        .view-controls {
            margin-left: auto;
            display: flex;
            gap: 8px;
        }
        .btn-icon {
            background: #182238;
            border: 1px solid #26334d;
            color: white;
            padding: 6px 12px;
            border-radius: 6px;
            font-size: 0.8rem;
            cursor: pointer;
        }
        .btn-icon:hover { border-color: var(--primary); }

        /* Split Screen Image Comparison */
        .comparison-container {
            position: relative;
            width: 100%;
            height: 100%;
            overflow: hidden;
            background-image: radial-gradient(#1e293b 1px, transparent 1px);
            background-size: 24px 24px;
            display: flex;
            align-items: center;
            justify-content: center;
        }

        .comp-layer {
            position: absolute;
            top: 0; left: 0; width: 100%; height: 100%;
            display: flex;
            align-items: center;
            justify-content: center;
            user-select: none;
        }
        .comp-layer img, .comp-layer svg {
            max-width: 90%;
            max-height: 90%;
            object-fit: contain;
            pointer-events: none;
        }

        .comp-after {
            clip-path: polygon(0 0, 50% 0, 50% 100%, 0 100%);
            z-index: 2;
        }

        .comp-slider-handle {
            position: absolute;
            top: 0; bottom: 0; left: 50%;
            width: 4px;
            background: var(--primary);
            box-shadow: 0 0 10px var(--primary-glow);
            z-index: 10;
            cursor: ew-resize;
            transform: translateX(-50%);
        }
        .comp-slider-handle::after {
            content: "↔";
            position: absolute;
            top: 50%; left: 50%;
            transform: translate(-50%, -50%);
            width: 32px; height: 32px;
            background: var(--primary);
            color: white;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: 800;
            font-size: 0.9rem;
            box-shadow: 0 0 15px var(--primary-glow);
        }

        .mode-labels {
            position: absolute;
            bottom: 15px;
            left: 20px; right: 20px;
            display: flex;
            justify-content: space-between;
            pointer-events: none;
            z-index: 20;
        }
        .mode-tag {
            background: rgba(15, 23, 42, 0.85);
            backdrop-filter: blur(8px);
            border: 1px solid var(--card-border);
            padding: 6px 14px;
            border-radius: 20px;
            font-size: 0.75rem;
            font-weight: 700;
            color: #34d399;
        }

        .progress-overlay {
            position: absolute;
            bottom: 30px;
            left: 50%;
            transform: translateX(-50%);
            background: rgba(9, 13, 22, 0.95);
            padding: 20px 40px;
            border-radius: 50px;
            border: 1px solid var(--primary);
            backdrop-filter: blur(15px);
            display: none;
            text-align: center;
            min-width: 380px;
            z-index: 100;
            box-shadow: 0 10px 30px rgba(0,0,0,0.8);
        }
        .prog-bar { height: 6px; background: #1e293b; border-radius: 3px; margin-top: 12px; overflow: hidden; }
        .prog-fill { height: 100%; background: linear-gradient(90deg, #10b981, #6366f1); width: 0%; transition: width 0.3s; }
        .status-text { font-size: 0.9rem; color: #34d399; font-weight: 700; }
    </style>
</head>
<body>
    <header>
        <div class="brand">
            <div class="brand-logo">V</div>
            <div>
                <div class="brand-title">Vetorizador AI Studio</div>
            </div>
            <span class="brand-badge">Motor Rust + OpenCV</span>
        </div>
        <div style="font-size: 0.8rem; color: var(--text-muted);">
            Vetorização de Ultra Alta Fidelidade & Exportação CAD/CNC
        </div>
    </header>

    <div class="container">
        <div class="sidebar">
            <div class="upload-zone" onclick="document.getElementById('fileInput').click()">
                <div style="font-size: 1.8rem; margin-bottom: 4px;">📂</div>
                <div style="font-weight: 700; font-size: 0.9rem; color: white;">Carregar Imagem</div>
                <div style="font-size: 0.72rem; color: var(--text-muted); margin-top: 2px;">PNG, JPG, WEBP, BMP</div>
                <input type="file" id="fileInput" accept="image/*" hidden>
            </div>

            <div class="presets-title">Presets Otimizados</div>
            <div class="preset-grid">
                <div class="preset-card active" data-preset="logo" onclick="selectPreset('logo')">
                    <div class="preset-icon">🚀</div>
                    <div class="preset-name">Logo HD</div>
                    <div class="preset-desc">Curvas suaves & K-Means</div>
                </div>
                <div class="preset-card" data-preset="illustration" onclick="selectPreset('illustration')">
                    <div class="preset-icon">🎨</div>
                    <div class="preset-name">Ilustração</div>
                    <div class="preset-desc">Cores riquíssimas</div>
                </div>
                <div class="preset-card" data-preset="cad" onclick="selectPreset('cad')">
                    <div class="preset-icon">📐</div>
                    <div class="preset-name">CAD / Laser</div>
                    <div class="preset-desc">Polígonos & Cantos 90°</div>
                </div>
                <div class="preset-card" data-preset="binary" onclick="selectPreset('binary')">
                    <div class="preset-icon">🖋️</div>
                    <div class="preset-name">Arte P/B</div>
                    <div class="preset-desc">Preto e Branco Puro</div>
                </div>
            </div>

            <div class="section-header">✨ Processamento de Imagem (IA / Visão)</div>

            <div class="control-group">
                <label>Super-Resolução (Upscale): <span class="val-badge" id="scaleVal">2x</span></label>
                <select id="scale">
                    <option value="1">1x (Original)</option>
                    <option value="2" selected>2x (Super Sampling HD)</option>
                    <option value="4">4x (Ultra Sampling 4K)</option>
                </select>
            </div>

            <div class="switch-row">
                <span>Quantização K-Means (Cores Limpas)</span>
                <label class="switch"><input type="checkbox" id="useKmeans" checked><span class="slider"></span></label>
            </div>

            <div class="control-group" id="kmeansColorGroup">
                <label>Número de Cores (K-Means): <span class="val-badge" id="nColorsVal">8</span></label>
                <input type="range" id="nColors" min="2" max="32" value="8" oninput="document.getElementById('nColorsVal').innerText=this.value">
            </div>

            <div class="control-group">
                <label>Realce de Nitidez (Sharpen)</label>
                <select id="sharpen">
                    <option value="off">Nenhum</option>
                    <option value="soft" selected>Suave (Recomendado)</option>
                    <option value="strong">Forte</option>
                </select>
            </div>

            <div class="control-group">
                <label>Redução de Ruído (Denoise)</label>
                <select id="denoise">
                    <option value="soft" selected>Suave (Filtro Bilateral)</option>
                    <option value="strong">Forte (Non-Local Means)</option>
                    <option value="off">Desativado</option>
                </select>
            </div>

            <div class="section-header">⚙️ Motor VTracer & Geometria</div>

            <div class="control-group">
                <label>Modo de Cor</label>
                <div class="btn-group">
                    <div class="toggle-btn active" data-group="color" data-val="color" onclick="setToggle(this)">🎨 Cores IA</div>
                    <div class="toggle-btn" data-group="color" data-val="binary" onclick="setToggle(this)">⚫ P/B</div>
                </div>
            </div>

            <div class="control-group">
                <label>Geometria das Curvas</label>
                <div class="btn-group">
                    <div class="toggle-btn active" data-group="style" data-val="spline" onclick="setToggle(this)">〰️ Bezier Suave</div>
                    <div class="toggle-btn" data-group="style" data-val="polygon" onclick="setToggle(this)">📐 Polígonos</div>
                </div>
            </div>

            <div class="switch-row">
                <span>Formas Empilhadas (Sem Furos)</span>
                <label class="switch"><input type="checkbox" id="hierarchical" checked><span class="slider"></span></label>
            </div>

            <div class="control-group">
                <label>Filtrar Poeira (Speckle): <span class="val-badge" id="dustVal">4px</span></label>
                <input type="range" id="dust" min="0" max="30" value="4" oninput="document.getElementById('dustVal').innerText=this.value+'px'">
            </div>

            <div class="control-group">
                <label>Precisão do Caminho (Precision): <span class="val-badge" id="pathPrecVal">8</span></label>
                <input type="range" id="pathPrec" min="1" max="10" value="8" oninput="document.getElementById('pathPrecVal').innerText=this.value">
            </div>

            <div class="control-group">
                <label>Preservar Cantos Retos: <span class="val-badge" id="cornVal">60°</span></label>
                <input type="range" id="corner" min="0" max="90" value="60" oninput="document.getElementById('cornVal').innerText=this.value+'°'">
            </div>

            <button class="btn-primary" id="startBtn" disabled>⚡ Vetorizar com Qualidade Máxima</button>

            <div class="download-grid">
                <button class="btn-dl" id="dlSvg" disabled>⚡ SVG</button>
                <button class="btn-dl" id="dlPdf" disabled>📄 PDF</button>
                <button class="btn-dl" id="dlDxf" disabled>📐 DXF (CAD)</button>
                <button class="btn-dl" id="dlPng" disabled>🖼️ PNG HD</button>
            </div>
        </div>

        <div class="main-area">
            <div class="stats-bar">
                <div class="stat-item">
                    <span class="stat-lbl">Caminhos:</span>
                    <span class="stat-val" id="statPaths">-</span>
                </div>
                <div class="stat-item">
                    <span class="stat-lbl">Nós Vetoriais:</span>
                    <span class="stat-val" id="statNodes">-</span>
                </div>
                <div class="stat-item">
                    <span class="stat-lbl">Cores:</span>
                    <span class="stat-val" id="statColors">-</span>
                </div>
                <div class="stat-item">
                    <span class="stat-lbl">Tamanho SVG:</span>
                    <span class="stat-val" id="statSize">-</span>
                </div>
                <div class="stat-item">
                    <span class="stat-lbl">Tempo:</span>
                    <span class="stat-val" id="statTime">-</span>
                </div>
                <div class="view-controls">
                    <button class="btn-icon" onclick="resetZoom()">🔍 Reset Zoom</button>
                </div>
            </div>

            <div class="comparison-container" id="compContainer">
                <div class="comp-layer comp-before" id="layerBefore">
                    <span style="color: var(--text-muted); font-size: 0.9rem;">Nenhuma imagem carregada</span>
                </div>
                <div class="comp-layer comp-after" id="layerAfter" style="display: none;">
                </div>
                <div class="comp-slider-handle" id="sliderHandle" style="display: none;"></div>

                <div class="mode-labels" id="modeLabels" style="display: none;">
                    <div class="mode-tag">VETOR SVG RESULTANTE</div>
                    <div class="mode-tag">IMAGEM ORIGINAL BITMAP</div>
                </div>
            </div>

            <div class="progress-overlay" id="progressOverlay">
                <div class="status-text" id="statusText">Iniciando Motor Rust...</div>
                <div class="prog-bar"><div class="prog-fill" id="progFill"></div></div>
            </div>
        </div>
    </div>

    <!-- Hidden State Inputs -->
    <input type="hidden" id="colorMode" value="color">
    <input type="hidden" id="styleMode" value="spline">

    <script>
        const API_BASE = window.location.protocol === 'file:' ? 'http://127.0.0.1:5000' : '';
        let currentImg = null;
        let currentSvg = null;
        let jobInterval = null;
        let isDragging = false;

        // Preset selector
        function selectPreset(name) {
            document.querySelectorAll('.preset-card').forEach(c => c.classList.remove('active'));
            document.querySelector(`.preset-card[data-preset="${name}"]`)?.classList.add('active');

            if (name === 'logo') {
                document.getElementById('scale').value = "2";
                document.getElementById('useKmeans').checked = true;
                document.getElementById('nColors').value = 8;
                document.getElementById('sharpen').value = "soft";
                document.getElementById('denoise').value = "soft";
                setToggleVal('color', 'color');
                setToggleVal('style', 'spline');
                document.getElementById('dust').value = 4;
                document.getElementById('pathPrec').value = 8;
                document.getElementById('corner').value = 60;
            } else if (name === 'illustration') {
                document.getElementById('scale').value = "2";
                document.getElementById('useKmeans').checked = false;
                document.getElementById('nColors').value = 24;
                document.getElementById('sharpen').value = "soft";
                document.getElementById('denoise').value = "soft";
                setToggleVal('color', 'color');
                setToggleVal('style', 'spline');
                document.getElementById('dust').value = 2;
                document.getElementById('pathPrec').value = 10;
                document.getElementById('corner').value = 45;
            } else if (name === 'cad') {
                document.getElementById('scale').value = "2";
                document.getElementById('useKmeans').checked = true;
                document.getElementById('nColors').value = 4;
                document.getElementById('sharpen').value = "strong";
                document.getElementById('denoise').value = "off";
                setToggleVal('color', 'color');
                setToggleVal('style', 'polygon');
                document.getElementById('dust').value = 5;
                document.getElementById('pathPrec').value = 10;
                document.getElementById('corner').value = 90;
            } else if (name === 'binary') {
                document.getElementById('scale').value = "2";
                document.getElementById('useKmeans').checked = false;
                document.getElementById('sharpen').value = "soft";
                document.getElementById('denoise').value = "soft";
                setToggleVal('color', 'binary');
                setToggleVal('style', 'spline');
                document.getElementById('dust').value = 4;
                document.getElementById('pathPrec').value = 8;
            }
            updateBadges();
        }

        function updateBadges() {
            document.getElementById('scaleVal').innerText = document.getElementById('scale').value + 'x';
            document.getElementById('nColorsVal').innerText = document.getElementById('nColors').value;
            document.getElementById('dustVal').innerText = document.getElementById('dust').value + 'px';
            document.getElementById('pathPrecVal').innerText = document.getElementById('pathPrec').value;
            document.getElementById('cornVal').innerText = document.getElementById('corner').value + '°';
        }

        function setToggleVal(group, val) {
            document.querySelectorAll(`.toggle-btn[data-group="${group}"]`).forEach(b => {
                if (b.dataset.val === val) b.classList.add('active');
                else b.classList.remove('active');
            });
            if (group === 'color') document.getElementById('colorMode').value = val;
            if (group === 'style') document.getElementById('styleMode').value = val;
        }

        function setToggle(el) {
            setToggleVal(el.dataset.group, el.dataset.val);
        }

        const fileInput = document.getElementById('fileInput');
        fileInput.onchange = e => {
            const file = e.target.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = ev => {
                currentImg = ev.target.result;
                document.getElementById('layerBefore').innerHTML = `<img id="origImg" src="${currentImg}">`;
                document.getElementById('layerAfter').style.display = 'none';
                document.getElementById('sliderHandle').style.display = 'none';
                document.getElementById('modeLabels').style.display = 'none';
                document.getElementById('startBtn').disabled = false;
                document.querySelectorAll('.btn-dl').forEach(b => b.disabled = true);
            };
            reader.readAsDataURL(file);
        };

        document.getElementById('startBtn').onclick = async () => {
            if (!currentImg) return;
            document.getElementById('startBtn').disabled = true;
            document.getElementById('progressOverlay').style.display = 'block';

            const payload = {
                image: currentImg,
                scale: parseFloat(document.getElementById('scale').value),
                useKmeans: document.getElementById('useKmeans').checked,
                nColors: parseInt(document.getElementById('nColors').value),
                sharpen: document.getElementById('sharpen').value,
                denoise: document.getElementById('denoise').value,
                colorMode: document.getElementById('colorMode').value,
                styleMode: document.getElementById('styleMode').value,
                hierarchical: document.getElementById('hierarchical').checked,
                dust: parseInt(document.getElementById('dust').value),
                pathPrecision: parseInt(document.getElementById('pathPrec').value),
                corner: parseInt(document.getElementById('corner').value)
            };

            try {
                const res = await fetch(`${API_BASE}/api/job`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });
                const data = await res.json();
                if (data.job_id) trackJob(data.job_id);
            } catch(e) {
                alert('Erro de conexão com o servidor Python');
                resetUI();
            }
        };

        function trackJob(id) {
            jobInterval = setInterval(async () => {
                try {
                    const res = await fetch(`${API_BASE}/api/job/${id}`);
                    const data = await res.json();

                    document.getElementById('statusText').innerText = data.status;
                    document.getElementById('progFill').style.width = data.progress + '%';

                    if (data.state === 'COMPLETED') {
                        clearInterval(jobInterval);
                        finish(data.result);
                    } else if (data.state === 'FAILED') {
                        clearInterval(jobInterval);
                        alert('Erro ao vetorizar: ' + data.error);
                        resetUI();
                    }
                } catch(e) { console.error(e); }
            }, 400);
        }

        function finish(res) {
            currentSvg = res.svg;

            // Render vector layer inside comp-after
            const layerAfter = document.getElementById('layerAfter');
            layerAfter.innerHTML = res.svg;
            layerAfter.style.display = 'flex';
            
            const svgEl = layerAfter.querySelector('svg');
            if (svgEl) {
                svgEl.style.width = '90%';
                svgEl.style.height = '90%';
            }

            document.getElementById('sliderHandle').style.display = 'block';
            document.getElementById('modeLabels').style.display = 'flex';
            setSplitPosition(50);

            // Update stats
            if (res.stats) {
                document.getElementById('statPaths').innerText = res.stats.pathCount;
                document.getElementById('statNodes').innerText = res.stats.nodeCount;
                document.getElementById('statColors').innerText = res.stats.colorCount;
                document.getElementById('statSize').innerText = res.stats.sizeKb + ' KB';
                document.getElementById('statTime').innerText = res.duration + 's';
            }

            resetUI();
            document.querySelectorAll('.btn-dl').forEach(b => b.disabled = false);
        }

        function resetUI() {
            document.getElementById('startBtn').disabled = false;
            setTimeout(() => document.getElementById('progressOverlay').style.display = 'none', 400);
        }

        // Split Slider Logic
        const compContainer = document.getElementById('compContainer');
        const handle = document.getElementById('sliderHandle');
        const layerAfter = document.getElementById('layerAfter');

        function setSplitPosition(percent) {
            percent = Math.max(0, Math.min(100, percent));
            handle.style.left = percent + '%';
            layerAfter.style.clipPath = `polygon(0 0, ${percent}% 0, ${percent}% 100%, 0 100%)`;
        }

        handle.onmousedown = () => isDragging = true;
        window.onmouseup = () => isDragging = false;
        window.onmousemove = e => {
            if (!isDragging) return;
            const rect = compContainer.getBoundingClientRect();
            const x = e.clientX - rect.left;
            const pct = (x / rect.width) * 100;
            setSplitPosition(pct);
        };

        function resetZoom() {
            setSplitPosition(50);
        }

        // Export Downloads
        document.getElementById('dlSvg').onclick = () => {
            if (!currentSvg) return;
            const blob = new Blob([currentSvg], {type: 'image/svg+xml;charset=utf-8'});
            saveAs(blob, 'vetor_hd.svg');
        };

        document.getElementById('dlPdf').onclick = async () => {
            if (!currentSvg) return;
            const btn = document.getElementById('dlPdf');
            btn.disabled = true;
            btn.innerText = 'Gerando...';

            try {
                const res = await fetch(`${API_BASE}/api/export/pdf`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ svg: currentSvg })
                });

                if (res.ok) {
                    const blob = await res.blob();
                    saveAs(blob, 'vetor_hd.pdf');
                } else alert('Erro ao gerar PDF');
            } catch(e) { alert('Erro na conexão'); }
            finally {
                btn.disabled = false;
                btn.innerText = '📄 PDF';
            }
        };

        document.getElementById('dlDxf').onclick = async () => {
            if (!currentSvg) return;
            const btn = document.getElementById('dlDxf');
            btn.disabled = true;
            btn.innerText = 'Gerando...';

            try {
                const res = await fetch(`${API_BASE}/api/export/dxf`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ svg: currentSvg })
                });

                if (res.ok) {
                    const blob = await res.blob();
                    saveAs(blob, 'vetor_cad.dxf');
                } else alert('Erro ao gerar DXF');
            } catch(e) { alert('Erro na conexão'); }
            finally {
                btn.disabled = false;
                btn.innerText = '📐 DXF (CAD)';
            }
        };

        document.getElementById('dlPng').onclick = () => {
            if (!currentSvg) return;
            const svgBlob = new Blob([currentSvg], {type: 'image/svg+xml;charset=utf-8'});
            const url = URL.createObjectURL(svgBlob);
            const img = new Image();
            img.onload = () => {
                const canvas = document.createElement('canvas');
                canvas.width = img.width * 2 || 2000;
                canvas.height = img.height * 2 || 2000;
                const ctx = canvas.getContext('2d');
                ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
                canvas.toBlob(blob => saveAs(blob, 'vetor_hd.png'));
                URL.revokeObjectURL(url);
            };
            img.src = url;
        };

        function saveAs(blob, name) {
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.style.display = 'none';
            a.href = url;
            a.download = name;
            document.body.appendChild(a);
            a.click();
            setTimeout(() => {
                document.body.removeChild(a);
                window.URL.revokeObjectURL(url);
            }, 100);
        }

        document.getElementById('scale').onchange = updateBadges;
    </script>
</body>
</html>
'''

class Processor(threading.Thread):
    def __init__(self, job_id, params):
        super().__init__()
        self.job_id = job_id
        self.params = params
        
    def update(self, prog, status, state='PROCESSING', result=None, error=None):
        JOBS[self.job_id] = {
            'progress': prog, 'status': status, 'state': state,
            'result': result, 'error': error, 'timestamp': time.time()
        }

    def run(self):
        start_time = time.time()
        try:
            self.update(10, "Decodificando imagem e preparando super-resolução...")
            
            # Decode Base64 Image
            img_data = base64.b64decode(self.params['image'].split(',')[1])
            nparr = np.frombuffer(img_data, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_UNCHANGED)
            
            # Handle Alpha Channel (composite on white background)
            if len(img.shape) == 3 and img.shape[2] == 4:
                alpha = img[:,:,3:] / 255.0
                bg = np.ones_like(img[:,:,:3], dtype=np.uint8) * 255
                img = (img[:,:,:3] * alpha + bg * (1.0 - alpha)).astype(np.uint8)
            elif len(img.shape) == 2:
                img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

            # 1. SUPER RESOLUTION / UPSCALE
            scale = float(self.params.get('scale', 1.0))
            if scale > 1.0:
                self.update(25, f"Visão IA: Aplicando Super Sampling {scale}x (Lanczos4)...")
                new_w = int(img.shape[1] * scale)
                new_h = int(img.shape[0] * scale)
                img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)

            # 2. DENOISING
            denoise = self.params.get('denoise', 'soft')
            if denoise == 'soft':
                self.update(35, "Visão IA: Filtragem Anisotrópica Bilateral...")
                img = cv2.bilateralFilter(img, d=9, sigmaColor=60, sigmaSpace=60)
            elif denoise == 'strong':
                self.update(35, "Visão IA: Removendo ruídos digitais (Non-Local Means)...")
                img = cv2.fastNlMeansDenoisingColored(img, None, 10, 10, 7, 21)

            # 3. K-MEANS COLOR QUANTIZATION
            use_kmeans = self.params.get('useKmeans', True)
            n_colors = int(self.params.get('nColors', 8))
            if use_kmeans and n_colors >= 2:
                self.update(45, f"Visão IA: Agrupando {n_colors} cores puras via K-Means...")
                h, w, c = img.shape
                data = img.reshape((-1, 3)).astype(np.float32)
                criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 1.0)
                _, labels, centers = cv2.kmeans(data, n_colors, None, criteria, 10, cv2.KMEANS_RANDOM_CENTERS)
                centers = np.uint8(centers)
                img = centers[labels.flatten()].reshape((h, w, c))

            # 4. SHARPENING
            sharpen = self.params.get('sharpen', 'soft')
            if sharpen == 'soft':
                self.update(55, "Visão IA: Realçando contornos com Unsharp Masking...")
                gaussian = cv2.GaussianBlur(img, (0, 0), 2.0)
                img = cv2.addWeighted(img, 1.4, gaussian, -0.4, 0)
            elif sharpen == 'strong':
                self.update(55, "Visão IA: Nitidez de borda máxima...")
                gaussian = cv2.GaussianBlur(img, (0, 0), 3.0)
                img = cv2.addWeighted(img, 1.8, gaussian, -0.8, 0)

            # Save temporary image for VTracer engine
            with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tf_in:
                cv2.imwrite(tf_in.name, img)
                in_path = tf_in.name

            out_path = in_path + ".svg"
            
            self.update(70, "Motor Rust: Acionado. Ajustando curvas Bezier de alta fidelidade...")

            # Prepare VTracer Parameters
            v_colormode = self.params.get('colorMode', 'color')
            v_mode = self.params.get('styleMode', 'spline')
            v_hierarchical = "stacked" if self.params.get('hierarchical', True) else "cutout"
            
            v_dust = int(self.params.get('dust', 4))
            v_precision = int(self.params.get('nColors', 8))
            v_path_precision = int(self.params.get('pathPrecision', 8))
            v_corner = int(self.params.get('corner', 60))
            
            # Execute VTracer
            vtracer.convert_image_to_svg_py(
                in_path,
                out_path,
                colormode=v_colormode,
                hierarchical=v_hierarchical,
                mode=v_mode,
                filter_speckle=v_dust,
                color_precision=v_precision,
                layer_difference=16,
                corner_threshold=v_corner,
                length_threshold=3.0,
                max_iterations=15,
                splice_threshold=45,
                path_precision=v_path_precision
            )
            
            self.update(90, "Calculando métricas e estatísticas vetoriais...")
            
            # Read output SVG
            with open(out_path, 'r', encoding='utf-8') as f:
                svg_content = f.read()
                
            stats = analyze_svg(svg_content)
            duration = round(time.time() - start_time, 2)

            # Cleanup
            try:
                os.remove(in_path)
                os.remove(out_path)
            except:
                pass
            
            self.update(100, "Vetorização concluída com sucesso!", state='COMPLETED', result={
                'svg': svg_content,
                'stats': stats,
                'duration': duration
            })
            
        except Exception as e:
            import traceback
            err_msg = str(e) or "Erro durante o processamento de vetorização."
            traceback.print_exc()
            self.update(0, "Erro Fatal", state='FAILED', error=err_msg)

@app.route('/')
def home():
    return render_template_string(HTML_TEMPLATE)

@app.route('/api/job', methods=['POST'])
def create_job():
    jid = str(uuid.uuid4())
    Processor(jid, request.json).start()
    return jsonify({'job_id': jid})

@app.route('/api/job/<jid>')
def get_job(jid):
    return jsonify(JOBS.get(jid, {'state': 'UNKNOWN'}))

@app.route('/api/export/pdf', methods=['POST'])
def pdf_exp():
    try:
        from svglib.svglib import svg2rlg
        from reportlab.graphics import renderPDF
        
        data = request.json
        svg_content = data['svg']

        with tempfile.NamedTemporaryFile(delete=False, suffix='.svg', mode='w', encoding='utf-8') as f:
            f.write(svg_content)
            temp_svg = f.name
            
        drawing = svg2rlg(temp_svg)
        try: os.remove(temp_svg)
        except: pass
        
        if not drawing:
            return "Erro ao converter SVG com svglib", 500

        pdf_path = tempfile.mktemp(suffix='.pdf')
        renderPDF.drawToFile(drawing, pdf_path)
        
        return send_file(pdf_path, as_attachment=True, download_name='vetor_hd.pdf')
        
    except ImportError:
        return "svglib ou reportlab não instalado.", 500
    except Exception as e:
        import traceback
        traceback.print_exc()
        return str(e), 500

@app.route('/api/export/dxf', methods=['POST'])
def dxf_exp():
    try:
        data = request.json
        svg_content = data['svg']

        doc = parse_svg_to_dxf(svg_content)
        
        dxf_path = tempfile.mktemp(suffix='.dxf')
        doc.saveas(dxf_path)
        
        return send_file(dxf_path, as_attachment=True, download_name='vetor_cad.dxf')
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return str(e), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
