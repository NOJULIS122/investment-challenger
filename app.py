"""Streamlit entry point. Run from the repository root."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / "src"))
from investment_challenger.ui import render_app

render_app()
