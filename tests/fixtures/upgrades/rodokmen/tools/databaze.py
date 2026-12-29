"""Small SQLite stand-in for the three calls the converter makes to the old workspace."""
import sqlite3


def otevri(rejstrik):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE osoby(gid, k, jmeno, zije);
        INSERT INTO osoby VALUES ('@I7@', 1, 'Mira Alder', 1), ('@I8@', 2, 'Ivo Alder', 0);
        CREATE TABLE aliasy(gid, gid_ponechany);
        INSERT INTO aliasy VALUES ('@I42@', '@I7@');
        CREATE TABLE rodice(dite, rodic, matka);
        INSERT INTO rodice VALUES ('@I7@', '@I8@', 0);
        CREATE TABLE udalosti_pramenu(gid, pramen, druh, datum);
        INSERT INTO udalosti_pramenu VALUES ('@I8@', 'r1', 'narozeni', '1890');
        CREATE TABLE zaznamy_osob(gid, klic);
        INSERT INTO zaznamy_osob VALUES ('@I7@', 'r1');
        CREATE TABLE badani(id, poradi, soubor, radek, vysledek, datum, text);
        INSERT INTO badani VALUES ('attempt', 1, 'notes.md', 3, 'nalezeno', '2020-03-01', 'Entry found');
        CREATE TABLE badani_osoby(id, gid, role, jak);
        INSERT INTO badani_osoby VALUES ('attempt', '@I7@', 'hledana', 'gid');
        CREATE TABLE evidence_polozky(id, nazev, stav, verejne);
        INSERT INTO evidence_polozky VALUES ('q1', 'Check the margin', 'k_provereni', 0);
        CREATE TABLE evidence_polozky_osoby(polozka, gid);
        INSERT INTO evidence_polozky_osoby VALUES ('q1', '@I7@');
        CREATE TABLE side_osoby(poradi);
        CREATE TABLE rodiny(id);
        CREATE TABLE manzele(id);
        CREATE TABLE udalosti(id);
        CREATE TABLE evidence_zdroje(id);
        CREATE TABLE evidence_zadosti(id);
        CREATE TABLE evidence_udalosti(id);
        CREATE TABLE evidence_udalosti_polozky(id);
    """)
    return db


def zapisy_podle_osob(db):
    return {"@I7@": ["r1"], "@I8@": ["r1"]}


def osoby_velke_rodiny(db):
    return {}
