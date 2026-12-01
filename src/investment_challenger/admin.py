"""Researcher-managed case assignments stored beside the local evaluations."""
from hashlib import sha256
from pathlib import Path
from secrets import compare_digest, token_hex
import os
import sqlite3

import streamlit as st

from .expert_ui import store

EXAMPLES = Path(__file__).resolve().parents[2] / 'examples'
CASES = {letter: EXAMPLES / f'fictional-case-{letter.lower()}.xlsx' for letter in ('A','B')}


def assignments(db, expert):
    with sqlite3.connect(db.path) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS participants (token TEXT PRIMARY KEY, label TEXT NOT NULL, cases TEXT NOT NULL)')
        record = conn.execute('SELECT cases FROM participants WHERE token=?', (expert,)).fetchone()
    return tuple(record[0]) if record else None


def case_digests(letters):
    return {sha256(CASES[letter].read_bytes()).hexdigest():letter for letter in letters}


def admin_page():
    st.header('Research administration')
    key = os.environ.get('IC_ADMIN_KEY')
    if not key:
        st.info('Set IC_ADMIN_KEY before launching the local server to enable researcher administration.')
        return
    supplied = st.text_input('Administrator key',type='password')
    if not compare_digest(supplied.encode(),key.encode()):
        return
    db = store()
    assignments(db, '')
    with st.form('new-participant',clear_on_submit=True):
        label = st.text_input('Participant label', placeholder='Practitioner 1')
        letters = st.multiselect('Assign cases', list(CASES), default=list(CASES))
        if st.form_submit_button('Generate participant link'):
            if not label.strip() or not letters:
                st.error('Enter a participant label and assign at least one case.')
            else:
                with sqlite3.connect(db.path) as conn:
                    conn.execute('INSERT INTO participants VALUES (?,?,?)',(token_hex(16),label.strip(),''.join(letters)))
    base = os.environ.get('IC_APP_URL','http://127.0.0.1:8501').rstrip('/')
    with sqlite3.connect(db.path) as conn:
        participants = conn.execute('SELECT token,label,cases FROM participants ORDER BY rowid').fetchall()
    for token,label,letters in participants:
        st.subheader(label)
        st.code(f'{base}/?mode=evaluation&expert={token}')
        status = [{'Case':letter,'Stage 1':db.load(token,digest,1) is not None,
                   'Stage 2':db.load(token,digest,2) is not None}
                  for digest,letter in case_digests(letters).items()]
        st.dataframe(status,hide_index=True)
        st.caption('All assigned cases complete' if all(row['Stage 2'] for row in status) else 'Assessments outstanding')
