import argparse
import asyncio
import ipaddress
import os
import queue
import sqlite3
import sys
import tempfile
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

APP_PATH = Path(sys.executable if getattr(sys, "frozen", False) else __file__)
DATABASE = APP_PATH.resolve().with_name("leituras-impressoras.sqlite3")
OIDS = (
    "1.3.6.1.2.1.25.3.2.1.3.1",
    "1.3.6.1.2.1.43.5.1.1.17.1",
    "1.3.6.1.2.1.43.10.2.1.4.1.1",
)


async def read_printer(address):
    from pysnmp.hlapi.v3arch.asyncio import (
        CommunityData, ContextData, ObjectIdentity, ObjectType, SnmpEngine,
        UdpTransportTarget, get_cmd,
    )
    from pysnmp.proto.rfc1905 import EndOfMibView, NoSuchInstance, NoSuchObject

    engine = SnmpEngine()
    try:
        target = await UdpTransportTarget.create((address, 161), timeout=3, retries=1)
        community = os.environ.get("IMPRESSORAS_SNMP_COMMUNITY") or "public"
        error, status, _, bindings = await get_cmd(
            engine, CommunityData(community, mpModel=1), target, ContextData(),
            *(ObjectType(ObjectIdentity(oid)) for oid in OIDS),
        )
        if error or status:
            raise RuntimeError(f"Falha na consulta SNMP: {error or status.prettyPrint()}")

        values = [value for _, value in bindings]
        if len(values) != len(OIDS) or any(
            isinstance(value, (EndOfMibView, NoSuchInstance, NoSuchObject))
            for value in values
        ):
            raise RuntimeError("A impressora não retornou todos os campos solicitados.")
        model, serial, total = (value.prettyPrint().strip() for value in values)
        if not model or not serial or not total.isdecimal():
            raise RuntimeError("A impressora retornou um modelo, serial ou contador inválido.")
        return model, serial, int(total)
    finally:
        engine.close_dispatcher()


def open_database():
    db = sqlite3.connect(DATABASE)
    try:
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS leituras (
                    id INTEGER PRIMARY KEY,
                    data TEXT NOT NULL,
                    ip TEXT NOT NULL,
                    modelo TEXT NOT NULL,
                    serial TEXT NOT NULL,
                    total INTEGER NOT NULL CHECK (total >= 0)
                )
            """)
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'impressoras'"
            ).fetchone():
                db.execute("BEGIN IMMEDIATE")
                db.execute("""
                    CREATE TABLE IF NOT EXISTS impressoras (
                        ip TEXT PRIMARY KEY,
                        nome TEXT NOT NULL
                    )
                """)
    except Exception:
        db.close()
        raise
    return db


def collect(address):
    address = str(ipaddress.IPv4Address(address.strip()))
    model, serial, total = asyncio.run(read_printer(address))
    reading = (
        datetime.now().astimezone().isoformat(timespec="seconds"),
        address, model, serial, total,
    )
    with closing(open_database()) as db, db:
        db.execute(
            "INSERT INTO leituras (data, ip, modelo, serial, total) VALUES (?, ?, ?, ?, ?)",
            reading,
        )
    return reading


def latest():
    with closing(open_database()) as db:
        return db.execute("""
            SELECT l.data, l.ip, l.modelo, l.serial, l.total
            FROM leituras AS l
            JOIN impressoras AS i ON i.ip = l.ip
            ORDER BY l.id DESC LIMIT 1
        """).fetchone()


def printers():
    with closing(open_database()) as db:
        return db.execute("SELECT ip, nome FROM impressoras ORDER BY nome, ip").fetchall()


def register(address, name):
    address = str(ipaddress.IPv4Address(address.strip()))
    with closing(open_database()) as db, db:
        db.execute("""
            INSERT INTO impressoras (ip, nome) VALUES (?, ?)
            ON CONFLICT(ip) DO UPDATE SET nome = excluded.nome
        """, (address, name.strip()))
    return address


def remove_printer(address):
    with closing(open_database()) as db, db:
        result = db.execute("DELETE FROM impressoras WHERE ip = ?", (address,))
        return result.rowcount > 0


def collect_batch(addresses):
    readings = []
    failures = []
    for address in addresses:
        try:
            readings.append(collect(address))
        except Exception as exc:
            failures.append((address, str(exc)))
    return readings, failures


def batch_report(readings, failures):
    sections = ["Relatório consolidado de impressoras"]
    sections.extend(report(reading).removeprefix("Relatório de impressora\n").rstrip()
                    for reading in readings)
    if failures:
        sections.append("Falhas na coleta\n" + "\n".join(
            f"{address}: {message}" for address, message in failures
        ))
    return "\n\n".join(sections) + "\n"


def report(reading):
    date, address, model, serial, total = reading
    return (
        "Relatório de impressora\n"
        f"Data da coleta: {date}\n"
        f"IP: {address}\n"
        f"Modelo: {model}\n"
        f"Serial: {serial}\n"
        f"Total de páginas: {total}\n"
    )


def export(reading, path):
    save_text(report(reading), path)


def save_text(content, path):
    Path(path).write_text(content, encoding="utf-8-sig")


def reports_directory():
    directory = DATABASE.parent / "relatorios"
    directory.mkdir(exist_ok=True)
    return directory


def backup_database(destination):
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError("Escolha um nome novo para o backup.")

    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        temporary = Path(directory, "backup.sqlite3")
        with closing(open_database()) as source, closing(sqlite3.connect(temporary)) as copy:
            source.backup(copy)
        temporary.rename(destination)


def run_gui():
    import customtkinter as ctk
    from tkinter import filedialog, messagebox

    root = ctk.CTk()
    root.title("Controle de Impressoras")
    root.geometry("740x550")
    root.minsize(640, 470)
    frame = ctk.CTkFrame(root)
    frame.pack(fill="both", expand=True, padx=20, pady=20)
    ctk.CTkLabel(frame, text="Controle de Impressoras",
                 font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 12))
    controls = ctk.CTkFrame(frame, fg_color="transparent")
    controls.pack(fill="x", padx=20)
    ctk.CTkLabel(controls, text="Impressora").pack(side="left", padx=(0, 10))
    selection = ctk.CTkComboBox(controls, values=[], state="readonly")
    selection.pack(side="left", fill="x", expand=True, padx=(0, 10))

    registration = ctk.CTkFrame(frame, fg_color="transparent")
    registration.pack(fill="x", padx=20, pady=(10, 0))
    address = ctk.CTkEntry(registration, placeholder_text="Endereço IP", width=145)
    address.pack(side="left", padx=(0, 8))
    name = ctk.CTkEntry(registration, placeholder_text="Nome opcional")
    name.pack(side="left", fill="x", expand=True, padx=(0, 8))
    results = ctk.CTkTextbox(frame, wrap="word")
    results.pack(fill="both", expand=True, padx=20, pady=14)
    status = ctk.CTkLabel(frame, text="", anchor="w", justify="left", wraplength=390)
    status.pack(fill="x", padx=20, pady=(0, 12))
    pending = queue.Queue()
    choices = {}
    export_content = ""
    export_name = ""

    def show(content, filename=""):
        nonlocal export_content, export_name
        export_content = content if filename else ""
        export_name = filename
        results.configure(state="normal")
        results.delete("1.0", "end")
        results.insert("1.0", content)
        results.configure(state="disabled")
        save_button.configure(state="normal" if filename else "disabled")

    def show_reading(reading):
        show(report(reading), f"impressora-{reading[1]}-{reading[0][:10]}.txt")

    def refresh(preferred):
        choices.clear()
        for ip, label in printers():
            display = f"{label} ({ip})" if label else ip
            choices[display] = ip
        selection.configure(values=list(choices))
        selection.set(next(
            (display for display, ip in choices.items() if ip == preferred),
            next(iter(choices), ""),
        ))

    def show_available_reading():
        previous = latest() if choices else None
        if previous:
            show_reading(previous)
        elif choices:
            show("Nenhuma leitura registrada.")
        else:
            show("Nenhuma impressora cadastrada.")

    def refresh(preferred):
        choices.clear()
        for ip, label in printers():
            display = f"{label} ({ip})" if label else ip
            choices[display] = ip
        selection.configure(values=list(choices))
        selection.set(next(
            (display for display, ip in choices.items() if ip == preferred),
            next(iter(choices), ""),
        ))

    def save_printer():
        try:
            ip = register(address.get(), name.get())
            refresh(ip)
        except ValueError:
            status.configure(text="Informe um endereço IPv4 válido.")
            return
        except sqlite3.Error as exc:
            status.configure(text=f"Falha ao salvar a impressora: {exc}")
            return
        address.delete(0, "end")
        name.delete(0, "end")
        status.configure(text=f"Cadastro salvo para {ip}.")

    def delete_selected():
        label = selection.get()
        ip = choices.get(label)
        if not ip:
            status.configure(text="Selecione uma impressora para excluir.")
            return
        if not messagebox.askyesno(
            "Excluir impressora",
            f"Excluir {label} do cadastro? As leituras anteriores serão mantidas.",
            parent=root,
        ):
            return
        try:
            removed = remove_printer(ip)
            refresh(None)
            show_available_reading()
        except sqlite3.Error as exc:
            status.configure(text=f"Falha ao excluir a impressora: {exc}")
            return
        status.configure(text=f"Impressora {ip} excluída." if removed else f"O IP {ip} já estava fora do cadastro.")

    def save():
        if not export_content:
            return
        try:
            directory = reports_directory()
        except OSError as exc:
            status.configure(text=f"Falha ao criar a pasta de relatórios: {exc}")
            return
        path = filedialog.asksaveasfilename(
            parent=root, defaultextension=".txt", filetypes=[("Texto", "*.txt")],
            initialdir=directory,
            initialfile=export_name,
        )
        if path:
            try:
                save_text(export_content, path)
            except OSError as exc:
                status.configure(text=f"Falha ao salvar: {exc}")
            else:
                status.configure(text=f"Relatório salvo em {path}")

    def save_backup():
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
        path = filedialog.asksaveasfilename(
            parent=root, defaultextension=".sqlite3",
            filetypes=[("Banco SQLite", "*.sqlite3")],
            initialfile=f"leituras-backup-{stamp}.sqlite3",
        )
        if path:
            try:
                backup_database(path)
            except (OSError, sqlite3.Error) as exc:
                status.configure(text=f"Falha ao salvar o backup: {exc}")
            else:
                status.configure(text=f"Backup salvo em {path}")

    def wait_for_result():
        try:
            readings, failures, batch = pending.get_nowait()
        except queue.Empty:
            root.after(100, wait_for_result)
            return
        collect_button.configure(state="normal")
        batch_button.configure(state="normal")
        delete_button.configure(state="normal")
        if batch:
            date = datetime.now().date().isoformat()
            show(batch_report(readings, failures), f"impressoras-{date}.txt" if readings else "")
            status.configure(text=f"{len(readings)} leituras registradas · {len(failures)} falhas")
        elif readings:
            show_reading(readings[0])
            status.configure(text="Leitura registrada no histórico.")
        else:
            show(batch_report(readings, failures))
            status.configure(text="A coleta não retornou uma leitura.")

    def start(batch=False):
        selected = choices.get(selection.get())
        targets = list(choices.values()) if batch else [selected] if selected else []
        if not targets:
            status.configure(text="Cadastre e selecione uma impressora.")
            return
        collect_button.configure(state="disabled")
        batch_button.configure(state="disabled")
        delete_button.configure(state="disabled")
        save_button.configure(state="disabled")
        status.configure(text=f"Consultando {len(targets)} impressora(s)…")

        def worker():
            readings, failures = collect_batch(targets)
            pending.put((readings, failures, batch))

        threading.Thread(target=worker, daemon=True).start()
        root.after(100, wait_for_result)

    collect_button = ctk.CTkButton(controls, text="Coletar", command=start, width=85)
    collect_button.pack(side="left")
    batch_button = ctk.CTkButton(
        controls, text="Coletar todas", command=lambda: start(batch=True), width=110,
    )
    batch_button.pack(side="left", padx=(8, 0))
    ctk.CTkButton(registration, text="Cadastrar / atualizar", command=save_printer).pack(side="left")
    delete_button = ctk.CTkButton(registration, text="Excluir impressora", command=delete_selected)
    delete_button.pack(side="left", padx=(8, 0))
    actions = ctk.CTkFrame(frame, fg_color="transparent")
    actions.pack(fill="x", padx=20, pady=(0, 8))
    save_button = ctk.CTkButton(actions, text="Exportar TXT", command=save)
    save_button.pack(side="left", padx=(0, 8))
    ctk.CTkButton(actions, text="Salvar backup", command=save_backup).pack(side="left")
    try:
        refresh(None)
        show_available_reading()
    except sqlite3.Error as exc:
        show("Não foi possível abrir o histórico.")
        status.configure(text=f"Falha ao abrir o histórico: {exc}")
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description="Controle de Impressoras")
    parser.add_argument("--coletar", action="store_true", help="coleta sem abrir a interface")
    parser.add_argument("--ip")
    parser.add_argument("--saida", type=Path, help="arquivo TXT (por padrão na pasta relatorios)")
    args = parser.parse_args()
    if not args.coletar:
        if args.saida:
            parser.error("--saida requer --coletar")
        run_gui()
        return

    if not args.ip:
        parser.error("--coletar requer --ip")

    try:
        reading = collect(args.ip)
        if args.saida:
            destination = args.saida
            if destination.parent == Path("."):
                destination = reports_directory() / destination
            export(reading, destination)
    except (ImportError, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Erro: {exc}\n")
    print(report(reading), end="")


if __name__ == "__main__":
    main()
