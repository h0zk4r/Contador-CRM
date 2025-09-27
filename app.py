from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import or_
from datetime import datetime, timedelta
import os
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
import io
from flask import Response, jsonify
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user

# Inicializamos las extensiones sin vincularlas a una app todavía
db = SQLAlchemy()
login_manager = LoginManager()


# -------------------------------
# Modelos
# -------------------------------
class Cliente(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(150), nullable=False)  # Nombre o Razón Social
    documento = db.Column(db.String(20), nullable=False)  # RUC/DNI/Carnet
    domicilio = db.Column(db.String(200))  # Domicilio fiscal
    contacto = db.Column(db.String(100))   # Persona de contacto
    email = db.Column(db.String(120))      # Email
    telefono = db.Column(db.String(20))    # Teléfono o celular

    # Relación con obligaciones
    obligaciones = db.relationship('Obligacion', backref='cliente', lazy=True)

    def __repr__(self):
        return f'<Cliente {self.nombre}>'

class Obligacion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'), nullable=False)
    tipo = db.Column(db.String(100), nullable=False)
    fecha_vencimiento = db.Column(db.Date, nullable=False)
    estado = db.Column(db.String(50), default="Pendiente")
    observaciones = db.Column(db.String(250))

class Tarea(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    descripcion = db.Column(db.String(300), nullable=False)
    fecha_limite = db.Column(db.Date)
    completada = db.Column(db.Boolean, default=False)

class Configuracion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    clave = db.Column(db.String(100), unique=True, nullable=False)
    valor = db.Column(db.String(300))

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

# -------------------------------
# Context Processor (para datos globales en plantillas)
# -------------------------------
@app.context_processor
def inject_global_config():
    """ Inyecta datos de configuración en todas las plantillas. """
    config_items = Configuracion.query.all()
    config_dict = {item.clave: item.valor for item in config_items}
    return dict(global_config=config_dict)

# -------------------------------
# Rutas principales
# -------------------------------
@app.route('/')
@login_required
def index():
    # 1. Total de clientes
    total_clientes = Cliente.query.count()

    # 2. Tareas pendientes
    tareas_pendientes = Tarea.query.filter_by(completada=False).count()

    # 3. Obligaciones que vencen en los próximos 7 días
    hoy = datetime.utcnow().date()
    proxima_semana = hoy + timedelta(days=7)
    vencimientos_semana = Obligacion.query.filter(
        Obligacion.fecha_vencimiento.between(hoy, proxima_semana),
        Obligacion.estado != 'Pagado'
    ).order_by(Obligacion.fecha_vencimiento.asc()).all()

    # 4. Últimos clientes agregados
    ultimos_clientes = Cliente.query.order_by(Cliente.id.desc()).limit(5).all()

    return render_template('index.html', active="inicio", total_clientes=total_clientes,
                           tareas_pendientes=tareas_pendientes, vencimientos_semana=vencimientos_semana,
                           ultimos_clientes=ultimos_clientes, datetime=datetime)

# -------------------------------
# Autenticación
# -------------------------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    
    # Verificamos si se debe mostrar el enlace de registro
    registration_enabled = User.query.count() == 0

    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            flash('¡Bienvenido de nuevo!', 'success')
            return redirect(url_for('index'))
        else:
            flash('Usuario o contraseña incorrectos.', 'danger')
    return render_template('login.html', registration_enabled=registration_enabled)

@app.route('/register', methods=['GET', 'POST'])
def register():
    # Si ya existe al menos un usuario, no se permite registrar más.
    if User.query.count() > 0:
        return redirect(url_for('login'))
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user_existente = User.query.filter_by(username=username).first()
        if user_existente:
            flash('El nombre de usuario ya existe.', 'warning')
        else:
            new_user = User(username=username)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()
            flash('¡Usuario registrado con éxito! Ahora puede iniciar sesión.', 'success')
            return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# -------------------------------
# Clientes
# -------------------------------
@app.route('/clientes', methods=['GET', 'POST'])
@login_required
def clientes():
    if request.method == 'POST':
        nombre = request.form['nombre']
        documento = request.form['documento']
        domicilio = request.form['domicilio']
        contacto = request.form['contacto']
        email = request.form['email']
        telefono = request.form['telefono']

        nuevo = Cliente(
            nombre=nombre,
            documento=documento,
            domicilio=domicilio,
            contacto=contacto,
            email=email,
            telefono=telefono
        )
        db.session.add(nuevo)
        db.session.commit()
        return redirect(url_for('clientes'))

    search_query = request.args.get('q', '')
    page = request.args.get('page', 1, type=int)
    
    query = Cliente.query
    if search_query:
        search_term = f"%{search_query}%"
        query = query.filter(or_(
            Cliente.nombre.ilike(search_term),
            Cliente.documento.ilike(search_term),
            Cliente.contacto.ilike(search_term)
        ))
    clientes_paginados = query.order_by(Cliente.nombre).paginate(page=page, per_page=10, error_out=False)
    return render_template('clientes.html', active="clientes", clientes=clientes_paginados, search_query=search_query)

@app.route('/clientes/buscar')
@login_required
def buscar_clientes():
    search_query = request.args.get('q', '')
    
    query = Cliente.query
    if search_query:
        search_term = f"%{search_query}%"
        query = query.filter(or_(
            Cliente.nombre.ilike(search_term),
            Cliente.documento.ilike(search_term),
            Cliente.contacto.ilike(search_term)
        ))
    
    clientes_encontrados = query.order_by(Cliente.nombre).all()
    # Renderizamos una plantilla parcial que solo contiene las filas de la tabla
    return render_template('_tabla_clientes_filas.html', clientes=clientes_encontrados)

@app.route('/clientes/ver/<int:id>')
@login_required
def ver_cliente(id):
    cliente = Cliente.query.get_or_404(id)
    # Pasamos también el objeto datetime para poder usarlo en la plantilla
    return render_template(
        'ver_cliente.html',
        cliente=cliente,
        active="clientes",
        datetime=datetime)

@app.route('/clientes/editar/<int:id>', methods=['GET', 'POST'])
@login_required
def editar_cliente(id):
    cliente = Cliente.query.get_or_404(id)
    if request.method == 'POST':
        cliente.nombre = request.form['nombre']
        cliente.documento = request.form['documento']
        cliente.domicilio = request.form['domicilio']
        cliente.contacto = request.form['contacto']
        cliente.email = request.form['email']
        cliente.telefono = request.form['telefono']
        db.session.commit()
        return redirect(url_for('clientes'))
    return render_template('editar_cliente.html', cliente=cliente, active="clientes")

@app.route('/clientes/eliminar/<int:id>')
@login_required
def eliminar_cliente(id):
    cliente = Cliente.query.get_or_404(id)
    db.session.delete(cliente)
    db.session.commit()
    return redirect(url_for('clientes'))

# -------------------------------
# Obligaciones
# -------------------------------
@app.route('/obligaciones')
@login_required
def obligaciones():
    page = request.args.get('page', 1, type=int)
    lista = Obligacion.query.order_by(Obligacion.fecha_vencimiento.desc()).paginate(page=page, per_page=10)
    clientes = Cliente.query.all()
    return render_template(
        'obligaciones.html',
        active="obligaciones",
        obligaciones_paginadas=lista,
        clientes=clientes,
        datetime=datetime
    )

@app.route('/obligaciones/nueva', methods=['POST'])
@login_required
def nueva_obligacion():
    cliente_id = request.form['cliente_id']
    tipo = request.form['tipo']
    fecha_vencimiento = datetime.strptime(request.form['fecha_vencimiento'], "%Y-%m-%d").date()
    observaciones = request.form.get('observaciones', '')

    obligacion = Obligacion(
        cliente_id=cliente_id,
        tipo=tipo,
        fecha_vencimiento=fecha_vencimiento,
        observaciones=observaciones
    )
    db.session.add(obligacion)
    db.session.commit()
    return redirect(url_for('obligaciones'))

@app.route('/obligaciones/editar/<int:id>', methods=['GET', 'POST'])
@login_required
def editar_obligacion(id):
    obligacion = Obligacion.query.get_or_404(id)
    if request.method == 'POST':
        obligacion.cliente_id = request.form['cliente_id']
        obligacion.tipo = request.form['tipo']
        obligacion.fecha_vencimiento = datetime.strptime(request.form['fecha_vencimiento'], "%Y-%m-%d").date()
        obligacion.estado = request.form['estado']
        obligacion.observaciones = request.form['observaciones']
        db.session.commit()
        return redirect(url_for('obligaciones'))
    clientes = Cliente.query.all()
    return render_template('editar_obligacion.html', obligacion=obligacion, clientes=clientes, active="obligaciones")

@app.route('/obligaciones/eliminar/<int:id>')
@login_required
def eliminar_obligacion(id):
    obligacion = Obligacion.query.get_or_404(id)
    db.session.delete(obligacion)
    db.session.commit()
    return redirect(url_for('obligaciones'))

@app.route('/obligaciones/<int:id>/<estado>')
@login_required
def cambiar_estado(id, estado):
    obligacion = Obligacion.query.get_or_404(id)
    obligacion.estado = estado
    db.session.commit()
    return redirect(url_for('obligaciones'))

# -------------------------------
# Otras páginas
# -------------------------------
@app.route('/tareas', methods=['GET', 'POST'])
@login_required
def tareas():
    if request.method == 'POST':
        descripcion = request.form['descripcion']
        fecha_limite_str = request.form.get('fecha_limite')
        fecha_limite = None
        if fecha_limite_str:
            fecha_limite = datetime.strptime(fecha_limite_str, "%Y-%m-%d").date()
        
        nueva_tarea = Tarea(descripcion=descripcion, fecha_limite=fecha_limite)
        db.session.add(nueva_tarea)
        db.session.commit()
        return redirect(url_for('tareas'))

    lista_tareas = Tarea.query.order_by(Tarea.completada, Tarea.fecha_limite.asc()).all()
    return render_template('tareas.html', active="tareas", tareas=lista_tareas, today=datetime.utcnow().date())

@app.route('/tareas/completar/<int:id>')
@login_required
def completar_tarea(id):
    tarea = Tarea.query.get_or_404(id)
    tarea.completada = not tarea.completada # Permite marcar y desmarcar
    db.session.commit()
    return redirect(url_for('tareas'))

@app.route('/tareas/eliminar/<int:id>')
@login_required
def eliminar_tarea(id):
    tarea = Tarea.query.get_or_404(id)
    db.session.delete(tarea)
    db.session.commit()
    return redirect(url_for('tareas'))

@app.route('/config', methods=['GET', 'POST'])
@login_required
def config():
    if request.method == 'POST':
        # Guardar logo si se subió uno
        if 'logo_estudio_file' in request.files:
            file = request.files['logo_estudio_file']
            if file.filename != '':
                filename = secure_filename(file.filename)
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                # Guardar el nombre del archivo en la DB
                logo_config = Configuracion.query.filter_by(clave='logo_estudio').first()
                if logo_config:
                    logo_config.valor = filename
                else:
                    db.session.add(Configuracion(clave='logo_estudio', valor=filename))

        # Lista de claves que esperamos del formulario
        claves_config = ['nombre_estudio', 'ruc_estudio', 'direccion_estudio', 'telefono_estudio', 'email_estudio', 'logo_estudio']
        for clave in claves_config:
            valor_form = request.form.get(clave, '')
            # No procesamos el logo aquí porque ya se manejó el archivo
            if clave == 'logo_estudio':
                continue
            # Buscamos si la configuración ya existe
            config_item = Configuracion.query.filter_by(clave=clave).first()
            if config_item:
                # Si existe, la actualizamos
                config_item.valor = valor_form
            else:
                # Si no existe, la creamos
                nueva_config = Configuracion(clave=clave, valor=valor_form)
                db.session.add(nueva_config)
        db.session.commit()
        return redirect(url_for('config'))

    # Para el GET, cargamos todas las configuraciones y las pasamos como un diccionario
    config_items = Configuracion.query.all()
    config_dict = {item.clave: item.valor for item in config_items}
    return render_template('config.html', active="config", config=config_dict)

@app.route('/plantillas')
@login_required
def plantillas():
    return render_template('plantillas.html', active="plantillas")

@app.route('/calendario')
@login_required
def calendario():
    return render_template('calendario.html', active="calendario")

# -------------------------------
# API para el Calendario
# -------------------------------
@app.route('/api/eventos')
@login_required
def api_eventos():
    obligaciones = Obligacion.query.all()
    eventos = []
    hoy = datetime.utcnow().date()

    for ob in obligaciones:
        # Asignar colores según el estado
        color = '#ffc107' # Pendiente (Naranja)
        if ob.estado == 'Pagado':
            color = '#28a745' # Pagado (Verde)
        elif ob.estado == 'Presentado':
            color = '#17a2b8' # Presentado (Celeste)
        elif ob.estado == 'Vencido' or (ob.fecha_vencimiento < hoy and ob.estado != 'Pagado'):
            color = '#dc3545' # Vencido (Rojo)

        eventos.append({
            'id': ob.id,
            'url': url_for('editar_obligacion', id=ob.id),
            'title': f"{ob.cliente.nombre} - {ob.tipo}",
            'start': ob.fecha_vencimiento.isoformat(),
            'color': color,
            'description': f"Estado: {ob.estado}<br>Obs: {ob.observaciones or 'N/A'}"
        })
    return jsonify(eventos)

# -------------------------------
# Importar / Exportar
# -------------------------------
@app.route('/exportar/<modelo>')
@login_required
def exportar_datos(modelo):
    if modelo == 'clientes':
        data = Cliente.query.all()
        columnas = ['id', 'nombre', 'documento', 'domicilio', 'contacto', 'email', 'telefono']
    elif modelo == 'obligaciones':
        data = Obligacion.query.all()
        columnas = ['id', 'cliente_id', 'tipo', 'fecha_vencimiento', 'estado', 'observaciones']
    elif modelo == 'tareas':
        data = Tarea.query.all()
        columnas = ['id', 'descripcion', 'fecha_limite', 'completada']
    else:
        return "Modelo no válido", 404

    # Crear CSV en memoria
    output = io.StringIO()
    writer = pd.DataFrame([{col: getattr(d, col) for col in columnas} for d in data]).to_csv(index=False)
    output.write(writer)
    output.seek(0)

    return Response(
        output,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename={modelo}.csv"}
    )

@app.route('/importar/clientes', methods=['POST'])
@login_required
def importar_clientes():
    if 'archivo_clientes' not in request.files:
        return redirect(url_for('config'))
    
    file = request.files['archivo_clientes']
    if file.filename == '' or not file.filename.endswith('.csv'):
        return redirect(url_for('config')) # Opcional: mostrar mensaje de error

    try:
        df = pd.read_csv(file)
        # Rellenar valores NaN/vacíos con strings vacíos para evitar errores
        df = df.fillna('')
        
        for _, row in df.iterrows():
            # Opcional: buscar si el cliente ya existe por 'documento' para evitar duplicados
            cliente_existente = Cliente.query.filter_by(documento=row['documento']).first()
            if not cliente_existente and row['documento']:
                nuevo_cliente = Cliente(
                    nombre=row['nombre'],
                    documento=row['documento'],
                    domicilio=row.get('domicilio', ''),
                    contacto=row.get('contacto', ''),
                    email=row.get('email', ''),
                    telefono=row.get('telefono', '')
                )
                db.session.add(nuevo_cliente)
        db.session.commit()
    except Exception as e:
        print(f"Error al importar: {e}") # Opcional: Loggear el error y mostrar un mensaje al usuario
    return redirect(url_for('clientes'))

# -------------------------------
# Inicializar DB
# -------------------------------

def create_app():
    """Crea y configura una instancia de la aplicación Flask (Application Factory)."""
    app = Flask(__name__)

    # --- Configuración ---
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'una-clave-secreta-por-defecto-para-desarrollo')
    
    # Usará la URL de la base de datos de Render si existe, si no, usará el archivo local sqlite.
    db_uri = os.environ.get('DATABASE_URL')
    if db_uri and db_uri.startswith("postgres://"):
        db_uri = db_uri.replace("postgres://", "postgresql://", 1)
    app.config['SQLALCHEMY_DATABASE_URI'] = db_uri or 'sqlite:///clientes.db'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    UPLOAD_FOLDER = 'static/uploads'
    app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

    # --- Inicializar Extensiones ---
    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'login'
    login_manager.login_message = "Por favor, inicie sesión para acceder a esta página."
    login_manager.login_message_category = "info"

    # --- Registrar Blueprints (Rutas) ---
    # Aquí es donde se registrarían las rutas si las moviéramos a otros archivos.
    # Por ahora, como están en este mismo archivo, Flask las encontrará.

    # --- Registrar Context Processors y otros ---
    app.context_processor(inject_global_config)

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    return app

app = create_app()
