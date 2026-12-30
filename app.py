import json
import os
import re
import unicodedata
from io import BytesIO
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Flask, abort, flash, redirect, render_template, request, url_for, send_file
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import JSONB

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-this-secret-before-deploying")
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://patrimonio:patrimonio@localhost:5432/patrimonio"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)

IN_STOCK = "PATRIMONIO"
IN_SECTOR = "SETOR"
MAINTENANCE = "MANUTENCAO"
WRITTEN_OFF = "BAIXADO"
STATUS_LABELS = {
    IN_STOCK: "No patrimônio",
    IN_SECTOR: "Em setor",
    MAINTENANCE: "Em manutenção",
    WRITTEN_OFF: "Baixado",
}


class AssetType(db.Model):
    __tablename__ = "asset_types"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.String(250), nullable=False, default="")
    fields = db.Column(JSONB, nullable=False, default=list)
    active = db.Column(db.Boolean, nullable=False, default=True)


class Sector(db.Model):
    __tablename__ = "sectors"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    description = db.Column(db.String(250), nullable=False, default="")
    active = db.Column(db.Boolean, nullable=False, default=True)


class Asset(db.Model):
    __tablename__ = "assets"
    id = db.Column(db.Integer, primary_key=True)
    patrimony_number = db.Column(db.String(60), unique=True, nullable=False)
    name = db.Column(db.String(160), nullable=False)
    asset_type_id = db.Column(db.Integer, db.ForeignKey("asset_types.id"), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    acquisition_date = db.Column(db.Date, nullable=True)
    acquisition_value = db.Column(db.Numeric(12, 2), nullable=True)
    status = db.Column(db.String(20), nullable=False, default=IN_STOCK)
    current_sector_id = db.Column(db.Integer, db.ForeignKey("sectors.id"), nullable=True)
    characteristics = db.Column(JSONB, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    asset_type = db.relationship("AssetType")
    current_sector = db.relationship("Sector")
    movements = db.relationship("Movement", back_populates="asset", order_by="Movement.moved_at.desc()")


class Movement(db.Model):
    __tablename__ = "movements"
    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("assets.id"), nullable=False)
    from_sector_id = db.Column(db.Integer, db.ForeignKey("sectors.id"), nullable=True)
    to_sector_id = db.Column(db.Integer, db.ForeignKey("sectors.id"), nullable=True)
    action = db.Column(db.String(24), nullable=False)
    note = db.Column(db.Text, nullable=False, default="")
    moved_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    asset = db.relationship("Asset", back_populates="movements")
    from_sector = db.relationship("Sector", foreign_keys=[from_sector_id])
    to_sector = db.relationship("Sector", foreign_keys=[to_sector_id])


class PatrimonialDocument(db.Model):
    __tablename__ = "patrimonial_documents"
    id = db.Column(db.Integer, primary_key=True)
    document_type = db.Column(db.String(24), nullable=False)
    number = db.Column(db.String(30), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    document_date = db.Column(db.Date, nullable=False, default=date.today)
    destination = db.Column(db.String(160), nullable=False, default="")
    reference = db.Column(db.String(160), nullable=False, default="")
    recipient = db.Column(db.String(160), nullable=False, default="")
    role = db.Column(db.String(120), nullable=False, default="")
    registration = db.Column(db.String(60), nullable=False, default="")
    unit = db.Column(db.String(160), nullable=False, default="")
    specification = db.Column(db.Text, nullable=False, default="")
    items = db.Column(JSONB, nullable=False, default=list)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("document_type", "number", "year", name="uq_document_number_year_type"),)


def slugify(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def get_asset(asset_id):
    return db.get_or_404(Asset, asset_id)


def parse_value(value):
    if not value.strip():
        return None
    try:
        return Decimal(value.strip().replace(".", "").replace(",", "."))
    except InvalidOperation:
        raise ValueError("Informe um valor de aquisição válido.")


def read_asset_form(asset=None):
    type_id = request.form.get("asset_type_id", type=int)
    asset_type = db.session.get(AssetType, type_id) if type_id else None
    if not asset_type or not asset_type.active:
        raise ValueError("Selecione um tipo de bem ativo.")
    code = request.form.get("patrimony_number", "").strip()
    name = request.form.get("name", "").strip()
    if not code or not name:
        raise ValueError("Número patrimonial e nome são obrigatórios.")
    characteristics = {}
    for field in asset_type.fields or []:
        value = request.form.get(f"characteristic_{field['key']}", "").strip()
        if field.get("required") and not value:
            raise ValueError(f"Preencha o campo {field['label']}.")
        if value:
            characteristics[field["key"]] = value
    status = request.form.get("destination", IN_STOCK)
    sector_id = request.form.get("sector_id", type=int)
    if status == IN_SECTOR and not sector_id:
        raise ValueError("Selecione o setor de destino.")
    if status not in (IN_STOCK, IN_SECTOR):
        raise ValueError("Destino inválido.")
    selected_sector = db.session.get(Sector, sector_id) if sector_id else None
    if status == IN_SECTOR and (not selected_sector or not selected_sector.active):
        raise ValueError("Selecione um setor ativo.")
    try:
        acquisition_date = date.fromisoformat(request.form["acquisition_date"]) if request.form.get("acquisition_date") else None
    except ValueError:
        raise ValueError("Informe uma data de aquisição válida.")
    target = asset or Asset()
    target.patrimony_number = code
    target.name = name
    target.asset_type = asset_type
    target.description = request.form.get("description", "").strip()
    target.acquisition_date = acquisition_date
    target.acquisition_value = parse_value(request.form.get("acquisition_value", ""))
    target.characteristics = characteristics
    return target, status, sector_id


@app.template_filter("brl")
def brl(value):
    if value is None:
        return "—"
    return (f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))


@app.context_processor
def common_context():
    return {"status_labels": STATUS_LABELS, "in_stock": IN_STOCK, "in_sector": IN_SECTOR}


@app.get("/")
def index():
    query = Asset.query.join(AssetType).outerjoin(Sector, Asset.current_sector_id == Sector.id)
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    type_id = request.args.get("type", type=int)
    if search:
        like = f"%{search}%"
        query = query.filter(db.or_(Asset.name.ilike(like), Asset.patrimony_number.ilike(like), Sector.name.ilike(like)))
    if status in STATUS_LABELS:
        query = query.filter(Asset.status == status)
    if type_id:
        query = query.filter(Asset.asset_type_id == type_id)
    assets = query.order_by(Asset.name).all()
    stats = {
        "total": db.session.query(func.count(Asset.id)).scalar() or 0,
        "stock": db.session.query(func.count(Asset.id)).filter_by(status=IN_STOCK).scalar() or 0,
        "sectors": db.session.query(func.count(Asset.id)).filter_by(status=IN_SECTOR).scalar() or 0,
        "maintenance": db.session.query(func.count(Asset.id)).filter_by(status=MAINTENANCE).scalar() or 0,
    }
    return render_template("index.html", assets=assets, stats=stats, types=AssetType.query.filter_by(active=True).order_by(AssetType.name).all(), q=search, selected_status=status, selected_type=type_id)


@app.route("/documentos", methods=["GET", "POST"])
def documents():
    if request.method == "POST":
        try:
            kind = request.form.get("document_type", "")
            if kind not in ("CAUTELA", "RESPONSABILIDADE", "ENTREGA"):
                raise ValueError("Selecione o tipo de documento.")
            number = request.form.get("number", "").strip()
            year = request.form.get("year", type=int) or date.today().year
            recipient = request.form.get("recipient", "").strip()
            if not number or not recipient:
                raise ValueError("Número e nome do servidor são obrigatórios.")
            if PatrimonialDocument.query.filter_by(document_type=kind, number=number, year=year).first():
                raise ValueError("Esse número já está cadastrado para o tipo e ano informados.")
            raw_ids = request.form.getlist("asset_ids", type=int)
            assets = Asset.query.filter(Asset.id.in_(raw_ids)).all() if raw_ids else []
            items = [{"asset_id": a.id, "item": str(i), "quantity": "1", "patrimony_number": a.patrimony_number,
                      "specification": a.name + (f" — {a.description}" if a.description else ""),
                      "observation": (a.characteristics or {}).get("observacao", "")} for i, a in enumerate(assets, start=1)]
            doc_date = date.fromisoformat(request.form.get("document_date", "") or date.today().isoformat())
            doc = PatrimonialDocument(document_type=kind, number=number, year=year, document_date=doc_date,
                destination=request.form.get("destination", "").strip(), reference=request.form.get("reference", "").strip(),
                recipient=recipient, role=request.form.get("role", "").strip(), registration=request.form.get("registration", "").strip(),
                unit=request.form.get("unit", "").strip(), specification=request.form.get("specification", "").strip(), items=items)
            db.session.add(doc); db.session.commit()
            flash("Documento registrado.", "success")
            return redirect(url_for("document_download", document_id=doc.id))
        except ValueError as error:
            db.session.rollback(); flash(str(error), "error")
    return render_template("documents.html", documents=PatrimonialDocument.query.order_by(PatrimonialDocument.year.desc(), PatrimonialDocument.number.desc()).all(), assets=Asset.query.filter(Asset.status != WRITTEN_OFF).order_by(Asset.name).all(), today=date.today())


@app.get("/documentos/<int:document_id>/docx")
def document_download(document_id):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt
    doc = db.get_or_404(PatrimonialDocument, document_id)
    word = Document()
    section = word.sections[0]; section.top_margin = Inches(.65); section.bottom_margin = Inches(.65)
    p = word.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("GOVERNO DO ESTADO DO AMAZONAS\nPOLÍCIA CIVIL DO AMAZONAS\nGERÊNCIA DE PATRIMÔNIO E ALMOXARIFADO — GERPAT"); run.bold = True; run.font.size = Pt(11)
    title = {"CAUTELA": "TERMO DE CAUTELA", "RESPONSABILIDADE": "TERMO DE RESPONSABILIDADE", "ENTREGA": "TERMO DE ENTREGA"}[doc.document_type]
    p = word.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER; p.add_run(f"{title} Nº {doc.number}/{doc.year}").bold = True
    word.add_paragraph(f"Manaus, {doc.document_date.strftime('%d/%m/%Y')}.")
    word.add_paragraph(f"Servidor(a): {doc.recipient}    Cargo: {doc.role}    Matrícula: {doc.registration}")
    word.add_paragraph(f"Unidade/setor de destino: {doc.destination or doc.unit}")
    if doc.reference: word.add_paragraph(f"Documento de referência: {doc.reference}")
    if doc.document_type == "RESPONSABILIDADE":
        word.add_paragraph("Declara, pelo presente documento, responsabilizar-se pelo uso, guarda e recebimento dos bens abaixo relacionados, observadas as normas aplicáveis e os procedimentos administrativos para qualquer remanejamento.")
    elif doc.document_type == "CAUTELA":
        word.add_paragraph(f"A Gerência de Patrimônio e Almoxarifado — GERPAT entrega em cautela ao(à) servidor(a) acima identificado(a) os materiais abaixo relacionados, para uso na unidade indicada. {doc.specification}")
    else:
        word.add_paragraph(f"Registra-se a entrega dos bens abaixo relacionados ao(à) servidor(a) e unidade indicados. {doc.specification}")
    table = word.add_table(rows=1, cols=5); table.style = "Table Grid"
    for c, label in zip(table.rows[0].cells, ["ITEM", "QUANT.", "TOMBO", "ESPECIFICAÇÃO", "OBS."]): c.text = label
    for item in doc.items or []:
        cells = table.add_row().cells
        for cell, value in zip(cells, [item.get("item", ""), item.get("quantity", "1"), item.get("patrimony_number", ""), item.get("specification", ""), item.get("observation", "")]): cell.text = str(value)
    if not doc.items:
        cells = table.add_row().cells
        for cell, value in zip(cells, ["1", "", "", doc.specification, ""]): cell.text = value
    word.add_paragraph("\n")
    sign = word.add_table(rows=2, cols=2); sign.style = "Table Grid"
    sign.cell(0,0).text = "Entregue por — GERPAT"; sign.cell(0,1).text = "Recebido por — servidor(a)"
    sign.cell(1,0).text = "\n\nNome / assinatura / data"; sign.cell(1,1).text = f"\n\n{doc.recipient} / assinatura / data"
    out = BytesIO(); word.save(out); out.seek(0)
    filename = f"{doc.document_type.lower()}-{doc.number}-{doc.year}.docx"
    return send_file(out, as_attachment=True, download_name=filename, mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.route("/importacao", methods=["GET", "POST"])
def import_assets():
    if request.method == "POST":
        from openpyxl import load_workbook
        upload = request.files.get("file")
        if not upload or not upload.filename.lower().endswith((".xlsx", ".csv")):
            flash("Envie uma planilha .xlsx ou arquivo .csv. Converta arquivos .xls antigos para .xlsx antes de importar.", "error")
            return redirect(url_for("import_assets"))
        try:
            if upload.filename.lower().endswith(".csv"):
                import csv, io
                rows = list(csv.DictReader(io.TextIOWrapper(upload.stream, encoding="utf-8-sig")))
                document_rows = []
            else:
                workbook = load_workbook(upload, read_only=True, data_only=True)
                def sheet_rows(sheet):
                    values = list(sheet.iter_rows(values_only=True))
                    header_row = next((i for i, row in enumerate(values) if any("tombo" in slugify(str(v or "")) for v in row)), None)
                    if header_row is None: header_row = next((i for i, row in enumerate(values) if any(str(v or "").strip() for v in row)), 0)
                    headers = [str(v or "").strip() for v in values[header_row]]
                    return [dict(zip(headers, row)) for row in values[header_row + 1:] if any(v is not None for v in row)]
                rows = sheet_rows(workbook["Bens"] if "Bens" in workbook.sheetnames else workbook.active)
                document_rows = sheet_rows(workbook["Documentos"]) if "Documentos" in workbook.sheetnames else []
            def val(row, *names):
                normalized = {slugify(str(k)): v for k, v in row.items() if k is not None}
                return next((str(normalized[slugify(n)]).strip() for n in names if normalized.get(slugify(n)) is not None and str(normalized[slugify(n)]).strip()), "")
            created = 0
            for row in rows:
                code = val(row, "tombo", "nº de tombo", "numero patrimonial", "número patrimonial")
                name = val(row, "objeto", "nome do bem", "bem", "especificacao", "especificação")
                if not code or not name or Asset.query.filter_by(patrimony_number=code).first(): continue
                kind_name = val(row, "tipo", "tipo de bem") or "Outros"
                kind = AssetType.query.filter(func.lower(AssetType.name) == kind_name.lower()).first()
                if not kind:
                    kind = AssetType(name=kind_name[:100], description="Criado pela importação", fields=[]); db.session.add(kind); db.session.flush()
                chars = {}
                for label, aliases in {"marca": ("marca",), "modelo": ("modelo",), "numero_de_serie": ("serie", "número de série", "numero de serie"), "observacao": ("observacao", "observação", "obs")}.items():
                    value = val(row, *aliases)
                    if value: chars[label] = value
                schema = list(kind.fields or [])
                known = {field.get("key") for field in schema}
                for key, label in (("marca", "Marca"), ("modelo", "Modelo"), ("numero_de_serie", "Número de série"), ("observacao", "Observação")):
                    if key in chars and key not in known: schema.append({"key": key, "label": label, "required": False})
                if schema != (kind.fields or []): kind.fields = schema
                status = IN_STOCK; sector = None
                sector_name = val(row, "setor", "destino")
                if sector_name:
                    sector = Sector.query.filter(func.lower(Sector.name) == sector_name.lower()).first()
                    if not sector: sector = Sector(name=sector_name[:120]); db.session.add(sector); db.session.flush()
                    status = IN_SECTOR
                acquisition_date = None
                raw_date = val(row, "data aquisicao", "data aquisição")
                if raw_date:
                    try: acquisition_date = date.fromisoformat(raw_date[:10])
                    except ValueError: pass
                raw_value = val(row, "valor aquisicao", "valor aquisição")
                value = None
                if raw_value:
                    try: value = parse_value(raw_value)
                    except ValueError: value = None
                db.session.add(Asset(patrimony_number=code, name=name[:160], asset_type=kind, description=val(row, "especificacao", "especificação", "descricao", "descrição"), acquisition_date=acquisition_date, acquisition_value=value, characteristics=chars, status=status, current_sector=sector))
                created += 1
            docs_created = 0
            for row in document_rows:
                number = val(row, "nº", "numero", "número", "numero do documento", "número do documento")
                recipient = val(row, "servidor", "recebedor", "responsavel", "responsável")
                if not number or not recipient: continue
                type_label = val(row, "tipo", "documento")
                kind = "RESPONSABILIDADE" if "respons" in type_label.lower() else ("ENTREGA" if "entrega" in type_label.lower() else "CAUTELA")
                year_value = val(row, "ano")
                raw_date = val(row, "data", "data do documento")
                parsed_date = date.today(); year = date.today().year
                if year_value:
                    try: year = int(year_value)
                    except ValueError: pass
                if raw_date:
                    try: parsed_date = date.fromisoformat(raw_date[:10]); year = parsed_date.year
                    except ValueError: pass
                if PatrimonialDocument.query.filter_by(document_type=kind, number=number, year=year).first(): continue
                db.session.add(PatrimonialDocument(document_type=kind, number=number, year=year, document_date=parsed_date,
                    destination=val(row, "destino"), reference=val(row, "documento/t.e.", "documento te", "referencia"),
                    recipient=recipient, role=val(row, "cargo"), registration=val(row, "matricula", "matrícula"), unit=val(row, "unidade"),
                    specification=val(row, "especificacao", "especificação"), items=[]))
                docs_created += 1
            db.session.commit(); flash(f"Importação concluída: {created} bem(ns) e {docs_created} documento(s). Duplicidades e linhas sem campos obrigatórios foram ignoradas.", "success")
        except Exception as error:
            db.session.rollback(); flash(f"Não foi possível importar a planilha: {error}", "error")
        return redirect(url_for("import_assets"))
    return render_template("import.html", count=Asset.query.count())


@app.get("/importacao/modelo.xlsx")
def import_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    book = Workbook(); ws = book.active; ws.title = "Bens"
    headers = ["ITEM", "OBJETO", "TIPO", "MARCA", "MODELO", "TOMBO", "SÉRIE", "ESPECIFICAÇÃO", "OBSERVAÇÃO", "SETOR", "DATA AQUISIÇÃO", "VALOR AQUISIÇÃO"]
    ws.append(headers)
    for cell in ws[1]: cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="9B7A32")
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    for i, header in enumerate(headers, 1): ws.column_dimensions[get_column_letter(i)].width = max(16, min(28, len(header) + 4))
    note = book.create_sheet("Instruções"); note.append(["Coluna", "Uso"])
    for row in [("TOMBO", "Obrigatório; deve ser único."), ("OBJETO", "Obrigatório; nome/descrição curta do bem."), ("TIPO", "Opcional; tipo do bem. Se não existir, será criado."), ("MARCA / MODELO / SÉRIE", "Características do bem."), ("ESPECIFICAÇÃO", "Descrição detalhada; também cobre a coluna ESPECIFICAÇÃO dos controles."), ("OBSERVAÇÃO", "Estado ou observação do material devolvido."), ("SETOR", "Em branco mantém no patrimônio; preenchido encaminha ao setor e cria o setor se necessário."), ("Compatibilidade", "Colunas OBJETO, MARCA, MODELO, TOMBO, SÉRIE e OBSERVAÇÃO correspondem à planilha MATERIAL DEVOLVIDO.")]: note.append(row)
    for cell in note[1]: cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="9B7A32")
    note.column_dimensions["A"].width = 28; note.column_dimensions["B"].width = 100
    docs = book.create_sheet("Documentos")
    doc_headers = ["Nº", "ANO", "TIPO", "DATA", "DESTINO", "DOCUMENTO/T.E.", "ESPECIFICAÇÃO", "SERVIDOR", "CARGO", "MATRÍCULA", "UNIDADE"]
    docs.append(doc_headers)
    for cell in docs[1]: cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="9B7A32")
    docs.freeze_panes = "A2"; docs.auto_filter.ref = docs.dimensions
    for i, header in enumerate(doc_headers, 1): docs.column_dimensions[get_column_letter(i)].width = max(16, min(30, len(header) + 4))
    out = BytesIO(); book.save(out); out.seek(0)
    return send_file(out, as_attachment=True, download_name="modelo_importacao_patrimonio.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/bens/novo", methods=["GET", "POST"])
def new_asset():
    if request.method == "POST":
        try:
            asset, destination, sector_id = read_asset_form()
            if Asset.query.filter_by(patrimony_number=asset.patrimony_number).first():
                raise ValueError("Já existe um bem com esse número patrimonial.")
            asset.status = IN_SECTOR if destination == IN_SECTOR else IN_STOCK
            asset.current_sector_id = sector_id if destination == IN_SECTOR else None
            db.session.add(asset)
            db.session.flush()
            if destination == IN_SECTOR:
                db.session.add(Movement(asset=asset, to_sector_id=sector_id, action="DESTINO", note="Setor definido no cadastro."))
            db.session.commit()
            flash("Bem cadastrado.", "success")
            return redirect(url_for("asset_detail", asset_id=asset.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
        except Exception:
            db.session.rollback()
            flash("Não foi possível cadastrar. Verifique os dados e tente novamente.", "error")
    return render_template("asset_form.html", asset=None, types=AssetType.query.filter_by(active=True).order_by(AssetType.name).all(), sectors=Sector.query.filter_by(active=True).order_by(Sector.name).all())


@app.route("/bens/<int:asset_id>/editar", methods=["GET", "POST"])
def edit_asset(asset_id):
    asset = get_asset(asset_id)
    if asset.status == WRITTEN_OFF:
        flash("Um bem baixado não pode ser editado.", "error")
        return redirect(url_for("asset_detail", asset_id=asset.id))
    if request.method == "POST":
        try:
            code = request.form.get("patrimony_number", "").strip()
            duplicate = Asset.query.filter(Asset.patrimony_number == code, Asset.id != asset.id).first()
            if duplicate:
                raise ValueError("Já existe um bem com esse número patrimonial.")
            asset, _, _ = read_asset_form(asset)
            db.session.commit()
            flash("Cadastro atualizado.", "success")
            return redirect(url_for("asset_detail", asset_id=asset.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
            asset = get_asset(asset_id)
        except Exception:
            db.session.rollback()
            flash("Não foi possível atualizar. Verifique os dados e tente novamente.", "error")
            asset = get_asset(asset_id)
    return render_template("asset_form.html", asset=asset, types=AssetType.query.filter_by(active=True).order_by(AssetType.name).all(), sectors=Sector.query.filter_by(active=True).order_by(Sector.name).all())


@app.get("/bens/<int:asset_id>")
def asset_detail(asset_id):
    return render_template("asset_detail.html", asset=get_asset(asset_id), sectors=Sector.query.filter_by(active=True).order_by(Sector.name).all())


@app.post("/bens/<int:asset_id>/movimentar")
def move_asset(asset_id):
    asset = get_asset(asset_id)
    action = request.form.get("action", "")
    note = request.form.get("note", "").strip()
    if asset.status == WRITTEN_OFF:
        flash("Não é possível movimentar um bem baixado.", "error")
        return redirect(url_for("asset_detail", asset_id=asset.id))
    prior_sector = asset.current_sector_id
    if action == "DESTINO":
        target_id = request.form.get("sector_id", type=int)
        target = db.session.get(Sector, target_id) if target_id else None
        if not target or not target.active:
            flash("Selecione um setor ativo.", "error")
            return redirect(url_for("asset_detail", asset_id=asset.id))
        asset.status, asset.current_sector_id = IN_SECTOR, target.id
        message = "Bem encaminhado ao setor."
        movement = Movement(asset=asset, from_sector_id=prior_sector, to_sector_id=target.id, action=action, note=note)
    elif action == "RETORNO":
        if asset.status not in (IN_SECTOR, MAINTENANCE):
            flash("Este bem não pode retornar ao patrimônio a partir da situação atual.", "error")
            return redirect(url_for("asset_detail", asset_id=asset.id))
        asset.status, asset.current_sector_id = IN_STOCK, None
        message = "Bem retornou ao patrimônio."
        movement = Movement(asset=asset, from_sector_id=prior_sector, action=action, note=note)
    elif action == "MANUTENCAO":
        asset.status = MAINTENANCE
        message = "Bem marcado para manutenção."
        movement = Movement(asset=asset, from_sector_id=prior_sector, action=action, note=note)
    elif action == "BAIXA":
        asset.status, asset.current_sector_id = WRITTEN_OFF, None
        message = "Baixa registrada."
        movement = Movement(asset=asset, from_sector_id=prior_sector, action=action, note=note)
    else:
        flash("Ação inválida.", "error")
        return redirect(url_for("asset_detail", asset_id=asset.id))
    db.session.add(movement)
    db.session.commit()
    flash(message, "success")
    return redirect(url_for("asset_detail", asset_id=asset.id))


@app.route("/setores", methods=["GET", "POST"])
def sectors():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("Informe o nome do setor.", "error")
        elif Sector.query.filter(func.lower(Sector.name) == name.lower()).first():
            flash("Esse setor já está cadastrado.", "error")
        else:
            db.session.add(Sector(name=name, description=request.form.get("description", "").strip()))
            db.session.commit()
            flash("Setor cadastrado.", "success")
            return redirect(url_for("sectors"))
    items = db.session.query(Sector, func.count(Asset.id).label("asset_count")).outerjoin(Asset, (Asset.current_sector_id == Sector.id) & (Asset.status == IN_SECTOR)).group_by(Sector.id).order_by(Sector.name).all()
    return render_template("sectors.html", sectors=items)


@app.post("/setores/<int:sector_id>/alternar")
def toggle_sector(sector_id):
    sector = db.get_or_404(Sector, sector_id)
    if sector.active and Asset.query.filter_by(current_sector_id=sector.id, status=IN_SECTOR).first():
        flash("Retire os bens alocados antes de desativar este setor.", "error")
    else:
        sector.active = not sector.active
        db.session.commit()
        flash("Setor atualizado.", "success")
    return redirect(url_for("sectors"))


@app.route("/tipos", methods=["GET", "POST"])
def types():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        raw_fields = request.form.get("fields", "")
        if not name:
            flash("Informe o nome do tipo.", "error")
        elif AssetType.query.filter(func.lower(AssetType.name) == name.lower()).first():
            flash("Esse tipo já está cadastrado.", "error")
        else:
            field_names = list(dict.fromkeys(v.strip() for v in raw_fields.splitlines() if v.strip()))
            fields = [{"key": slugify(label) or f"campo_{i}", "label": label, "required": False} for i, label in enumerate(field_names, start=1)]
            keys = [field["key"] for field in fields]
            if len(keys) != len(set(keys)):
                flash("Os nomes dos campos devem ser diferentes.", "error")
            else:
                db.session.add(AssetType(name=name, description=description, fields=fields))
                db.session.commit()
                flash("Tipo de bem cadastrado.", "success")
                return redirect(url_for("types"))
    return render_template("types.html", types=AssetType.query.order_by(AssetType.name).all())


@app.post("/tipos/<int:type_id>/alternar")
def toggle_type(type_id):
    asset_type = db.get_or_404(AssetType, type_id)
    if asset_type.active and Asset.query.filter_by(asset_type_id=type_id).first():
        flash("Esse tipo já possui bens cadastrados e não pode ser desativado.", "error")
    else:
        asset_type.active = not asset_type.active
        db.session.commit()
        flash("Tipo atualizado.", "success")
    return redirect(url_for("types"))


def initialize_database():
    db.create_all()
    defaults = [
        ("Informática", "Computadores, monitores e periféricos", "Marca\nModelo\nNúmero de série\nProcessador\nMemória RAM\nArmazenamento"),
        ("Veículo", "Veículos e equipamentos de transporte", "Marca\nModelo\nPlaca\nRenavam\nAno\nCombustível"),
        ("Mobiliário", "Móveis e itens de escritório", "Material\nCor\nDimensões\nFabricante"),
        ("Equipamento", "Máquinas e equipamentos em geral", "Marca\nModelo\nNúmero de série\nVoltagem\nFabricante"),
        ("Outros", "Demais bens patrimoniais", "Marca\nModelo\nNúmero de série\nFabricante"),
    ]
    for name, description, text_fields in defaults:
        if not AssetType.query.filter_by(name=name).first():
            fields = [{"key": slugify(label), "label": label, "required": False} for label in text_fields.splitlines()]
            db.session.add(AssetType(name=name, description=description, fields=fields))
    db.session.commit()


if __name__ == "__main__":
    with app.app_context():
        initialize_database()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG") == "1")
