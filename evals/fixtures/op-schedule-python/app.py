import os

import psycopg
from flask import Flask, jsonify

app = Flask(__name__)


def db():
    return psycopg.connect(os.environ["DATABASE_URL"])


@app.get("/")
def index():
    with db() as conn:
        count = conn.execute("select count(*) from events").fetchone()[0]
    return jsonify(events=count)


@app.post("/events")
def add_event():
    with db() as conn:
        conn.execute("insert into events (kind, created_at) values ('visit', now())")
    return "", 201
