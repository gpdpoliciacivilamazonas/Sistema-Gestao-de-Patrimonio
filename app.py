import json
import os
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Flask, abort, flash, redirect, render_template, request, url_for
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
