# 🎨 Vetorizador de Imagens Profissional

Sistema de vetorização de imagens com frontend HTML e backend Python usando bibliotecas especializadas.

## 🚀 Características

- **Frontend**: Interface HTML moderna e responsiva
- **Backend**: Python Flask com bibliotecas profissionais
- **Vetorização**: Suporta vtracer (Rust) e potrace
- **Exportação**: SVG e PDF de alta qualidade
- **Parâmetros Ajustáveis**: Controle total sobre o processo

## 📋 Pré-requisitos

- Python 3.8 ou superior
- pip (gerenciador de pacotes Python)
- (Opcional) Rust e Cargo para vtracer

## 🔧 Instalação

### 1. Instalar dependências Python

```bash
pip install -r requirements.txt
```

### 2. (Opcional) Instalar vtracer para melhor qualidade

**Windows:**
```bash
# Instalar Rust
# Baixe de: https://rustup.rs/

# Instalar vtracer
cargo install vtracer
```

**Linux/Mac:**
```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
cargo install vtracer
```

### 3. Iniciar o servidor

```bash
python app.py
```

O servidor estará disponível em: `http://localhost:5000`

### 4. Abrir o frontend

Abra o arquivo `vectorizer.html` no seu navegador ou acesse:
```
file:///C:/Users/limat/Desktop/aguila%20logo/vectorizer.html
```

## 🎯 Como Usar

1. **Carregar Imagem**: Arraste e solte ou clique para selecionar
2. **Ajustar Parâmetros**: Configure limiar, suavização, cores, etc.
3. **Vetorizar**: Clique em "Vetorizar Imagem"
4. **Exportar**: Baixe como SVG ou PDF

## 🔍 Métodos de Vetorização

### vtracer (Recomendado)
- Vetorização de alta qualidade
- Suporte a cores completo
- Algoritmo baseado em Rust (rápido)
- Melhor para logos e ilustrações

### potrace (Fallback)
- Vetorização clássica
- Monocromático
- Algoritmo confiável
- Bom para silhuetas e arte em preto e branco

## ⚙️ Parâmetros

- **Modo de Cor**: Monocromático, Escalas de Cinza, Colorido
- **Filter Speckle**: Remove ruídos pequenos (1-50)
- **Corner Threshold**: Detecção de cantos (0-180)
- **Length Threshold**: Simplificação de caminhos (0.1-10.0)
- **Path Precision**: Precisão decimal dos caminhos (1-10)

## 📁 Estrutura do Projeto

```
aguila logo/
├── app.py                 # Backend Flask
├── vectorizer.html        # Frontend
├── requirements.txt       # Dependências Python
├── README.md             # Este arquivo
├── uploads/              # Imagens temporárias
└── outputs/              # Resultados gerados
```

## 🐛 Solução de Problemas

### Erro: "No vectorization library available"
- Instale vtracer: `cargo install vtracer`
- OU instale pypotrace: `pip install pypotrace`

### Erro: "CORS policy"
- Certifique-se de que o backend está rodando
- Verifique se a porta 5000 está livre

### Erro ao exportar PDF
- Instale cairo: 
  - Windows: Baixe de https://www.cairographics.org/
  - Linux: `sudo apt-get install libcairo2-dev`
  - Mac: `brew install cairo`

## 📝 Licença

Projeto de código aberto para fins educacionais.

## 🤝 Contribuições

Sugestões e melhorias são bem-vindas!
