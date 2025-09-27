from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import or_
from datetime import datetime, timedelta
import os
import secrets
from PIL import Image
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
import io
from flask import Response, jsonify
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_migrate import Migrate

# Define la convención de nombres para las constraints de la base de datos.
# Esto soluciona el error "ValueError: Constraint must have a name" con SQLite.
metadata = SQLAlchemy().metadata
metadata.naming_convention = {
    "ix": 'ix_%(column_0_label)s',
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s"
}

# Inicializamos las extensiones sin vincularlas a una app todavía
db = SQLAlchemy(metadata=metadata)
login_manager = LoginManager()
migrate = Migrate()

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
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    image_file = db.Column(db.String(20), nullable=False, default='default.jpg')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


# -------------------------------
# Rutas principales
# -------------------------------
# Estas funciones se registrarán dentro de create_app()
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

def register():
    # Si ya existe al menos un usuario, no se permite registrar más.
    if User.query.count() > 0:
        return redirect(url_for('login'))
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        email = request.form['email']
        if User.query.filter_by(username=username).first():
            flash('El nombre de usuario ya existe.', 'warning')
        elif User.query.filter_by(email=email).first():
            flash('El correo electrónico ya está en uso.', 'warning')
        else:
            # El primer usuario registrado siempre será un administrador
            new_user = User(username=username, email=email, is_admin=True)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()
            flash('¡Usuario registrado con éxito! Ahora puede iniciar sesión.', 'success')
            return redirect(url_for('login'))
    return render_template('register.html')


def logout():
    logout_user()
    return redirect(url_for('login'))

def save_picture(form_picture):
    """Guarda y redimensiona la imagen de perfil subida."""
    from flask import current_app
    random_hex = secrets.token_hex(8)
    _, f_ext = os.path.splitext(form_picture.filename)
    picture_fn = random_hex + f_ext
    picture_path = os.path.join(current_app.root_path, 'static/uploads', picture_fn)

    # Redimensionar la imagen
    output_size = (150, 150)
    i = Image.open(form_picture)
    i.thumbnail(output_size)
    i.save(picture_path)

    return picture_fn

@login_required
def perfil():
    """Muestra la página de perfil y maneja la actualización de la foto."""
    if request.method == 'POST':
        if 'picture' in request.files:
            file = request.files['picture']
            if file.filename != '':
                # Borrar la foto anterior si no es la de por defecto
                if current_user.image_file != 'default.jpg':
                    old_picture_path = os.path.join(app.root_path, 'static/uploads', current_user.image_file)
                    if os.path.exists(old_picture_path):
                        os.remove(old_picture_path)
                
                picture_file = save_picture(file)
                current_user.image_file = picture_file
                db.session.commit()
                flash('¡Tu foto de perfil ha sido actualizada!', 'success')
                return redirect(url_for('perfil'))

    return render_template('perfil.html', active="perfil")


# -------------------------------
# Administración
# -------------------------------
from functools import wraps

def admin_required(f):
    """Decorador para restringir el acceso solo a administradores."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash("Acceso no autorizado. Se requiere rol de administrador.", "danger")
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function

@login_required
@admin_required
def admin_usuarios():
    """Muestra la página de gestión de usuarios."""
    usuarios = User.query.order_by(User.id).all()
    return render_template('admin_usuarios.html', usuarios=usuarios, active="admin_usuarios")

@login_required
@admin_required
def admin_crear_usuario():
    """Procesa el formulario para crear un nuevo usuario."""
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        
        # Solo el super-admin (id=1) puede crear otros administradores.
        is_admin = 'is_admin' in request.form
        if is_admin and current_user.id != 1:
            flash("Solo el super-administrador puede crear otros administradores.", "warning")
            is_admin = False # Forzar a que el nuevo usuario no sea admin

        if User.query.filter_by(username=username).first():
            flash(f'El nombre de usuario "{username}" ya existe.', 'danger')
        elif User.query.filter_by(email=email).first():
            flash(f'El email "{email}" ya está en uso.', 'danger')
        else:
            new_user = User(username=username, email=email, is_admin=is_admin)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()
            flash(f'Usuario "{username}" creado con éxito.', 'success')
    return redirect(url_for('admin_usuarios'))

@login_required
@admin_required
def admin_eliminar_usuario(user_id):
    """Elimina un usuario."""
    # Evitar que un admin se elimine a sí mismo
    if current_user.id == user_id:
        flash("No puedes eliminar tu propia cuenta de administrador.", "danger")
        return redirect(url_for('admin_usuarios'))

    user_a_eliminar = User.query.get_or_404(user_id)
    
    # Solo el super-admin (id=1) puede eliminar a otros administradores.
    if user_a_eliminar.is_admin and current_user.id != 1:
        flash("Solo el super-administrador puede eliminar a otros administradores.", "danger")
        return redirect(url_for('admin_usuarios'))

    db.session.delete(user_a_eliminar)
    db.session.commit()
    flash(f"Usuario '{user_a_eliminar.username}' eliminado con éxito.", "success")
    return redirect(url_for('admin_usuarios'))

@login_required
@admin_required
def admin_editar_usuario(user_id):
    """Muestra y procesa el formulario para editar un usuario."""
    user_a_editar = User.query.get_or_404(user_id)

    # Un admin normal no puede editar al super-admin (id=1)
    if user_a_editar.id == 1 and current_user.id != 1:
        flash("No tienes permiso para editar al super-administrador.", "danger")
        return redirect(url_for('admin_usuarios'))

    if request.method == 'POST':
        # Actualizar datos básicos
        new_username = request.form['username']
        new_email = request.form['email']

        # Validar que el nuevo username no esté en uso por OTRO usuario
        if new_username != user_a_editar.username and User.query.filter_by(username=new_username).first():
            flash(f'El nombre de usuario "{new_username}" ya existe.', 'danger')
            return redirect(url_for('admin_editar_usuario', user_id=user_id))

        # Validar que el nuevo email no esté en uso por OTRO usuario
        if new_email != user_a_editar.email and User.query.filter_by(email=new_email).first():
            flash(f'El email "{new_email}" ya está en uso.', 'danger')
            return redirect(url_for('admin_editar_usuario', user_id=user_id))

        user_a_editar.username = new_username
        user_a_editar.email = new_email
        
        # Solo se puede cambiar el rol si no es el usuario actual
        if current_user.id != user_a_editar.id:
            # Y solo el super-admin (id=1) puede cambiar el rol de otros
            if current_user.id == 1:
                user_a_editar.is_admin = 'is_admin' in request.form
            elif 'is_admin' in request.form != user_a_editar.is_admin:
                flash("Solo el super-administrador puede cambiar el rol de otros usuarios.", "warning")

        db.session.commit()
        flash(f'Usuario "{user_a_editar.username}" actualizado con éxito.', 'success')
        return redirect(url_for('admin_usuarios'))

    return render_template('admin_editar_usuario.html', user=user_a_editar, active="admin_usuarios")

@login_required
@admin_required
def admin_cambiar_password(user_id):
    """Procesa el cambio de contraseña para un usuario."""
    if request.method == 'POST':
        user_a_editar = User.query.get_or_404(user_id)
        password = request.form['password']
        user_a_editar.set_password(password)
        db.session.commit()
        flash(f"Contraseña del usuario '{user_a_editar.username}' actualizada con éxito.", "success")
    return redirect(url_for('admin_editar_usuario', user_id=user_id))


# -------------------------------
# Clientes
# -------------------------------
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

def ver_cliente(id):
    cliente = Cliente.query.get_or_404(id)
    # Pasamos también el objeto datetime para poder usarlo en la plantilla
    return render_template(
        'ver_cliente.html',
        cliente=cliente,
        active="clientes",
        datetime=datetime)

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

def eliminar_cliente(id):
    cliente = Cliente.query.get_or_404(id)
    db.session.delete(cliente)
    db.session.commit()
    return redirect(url_for('clientes'))

# -------------------------------
# Obligaciones
# -------------------------------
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

def eliminar_obligacion(id):
    obligacion = Obligacion.query.get_or_404(id)
    db.session.delete(obligacion)
    db.session.commit()
    return redirect(url_for('obligaciones'))

def cambiar_estado(id, estado):
    obligacion = Obligacion.query.get_or_404(id)
    obligacion.estado = estado
    db.session.commit()
    return redirect(url_for('obligaciones'))

# -------------------------------
# Otras páginas
# -------------------------------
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

def completar_tarea(id):
    tarea = Tarea.query.get_or_404(id)
    tarea.completada = not tarea.completada # Permite marcar y desmarcar
    db.session.commit()
    return redirect(url_for('tareas'))

def eliminar_tarea(id):
    tarea = Tarea.query.get_or_404(id)
    db.session.delete(tarea)
    db.session.commit()
    return redirect(url_for('tareas'))

def config():
    # app.config['UPLOAD_FOLDER'] se configura dentro de create_app,
    # por lo que necesitamos el contexto de la app para acceder a él.
    from flask import current_app
    if request.method == 'POST':
        # Guardar logo si se subió uno
        if 'logo_estudio_file' in request.files:
            file = request.files['logo_estudio_file']
            if file.filename != '':
                filename = secure_filename(file.filename)
                file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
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

def plantillas():
    return render_template('plantillas.html', active="plantillas")

def calendario():
    return render_template('calendario.html', active="calendario")

# -------------------------------
# API para el Calendario
# -------------------------------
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
# Application Factory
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
    migrate.init_app(app, db)
    login_manager.init_app(app)
    login_manager.login_view = 'login'
    login_manager.login_message = "Por favor, inicie sesión para acceder a esta página."
    login_manager.login_message_category = "info"

    with app.app_context():
        # Crear carpeta de uploads si no existe
        if not os.path.exists(app.config['UPLOAD_FOLDER']):
            os.makedirs(app.config['UPLOAD_FOLDER'])

        # --- Registrar Context Processors y otros ---
        @app.context_processor
        def inject_global_config():
            """ Inyecta datos de configuración en todas las plantillas. """
            # Evita errores durante la creación inicial de la DB
            try:
                config_items = Configuracion.query.all()
                config_dict = {item.clave: item.valor for item in config_items}
                return dict(global_config=config_dict)
            except Exception:
                return dict(global_config={})

        @login_manager.user_loader
        def load_user(user_id):
            return User.query.get(int(user_id))

        # --- Registrar Rutas ---
        app.add_url_rule('/', view_func=index)
        app.add_url_rule('/login', view_func=login, methods=['GET', 'POST'])
        app.add_url_rule('/register', view_func=register, methods=['GET', 'POST'])
        app.add_url_rule('/logout', view_func=logout)
        app.add_url_rule('/perfil', view_func=perfil, methods=['GET', 'POST'])
        app.add_url_rule('/clientes', view_func=clientes, methods=['GET', 'POST'])
        app.add_url_rule('/clientes/buscar', view_func=buscar_clientes)
        app.add_url_rule('/admin/usuarios', view_func=admin_usuarios)
        app.add_url_rule('/admin/usuarios/crear', view_func=admin_crear_usuario, methods=['POST'])
        app.add_url_rule('/admin/usuarios/eliminar/<int:user_id>', view_func=admin_eliminar_usuario, methods=['GET'])
        app.add_url_rule('/admin/usuarios/editar/<int:user_id>', view_func=admin_editar_usuario, methods=['GET', 'POST'])
        app.add_url_rule('/admin/usuarios/cambiar_password/<int:user_id>', view_func=admin_cambiar_password, methods=['POST'])
        app.add_url_rule('/clientes/ver/<int:id>', view_func=ver_cliente)
        app.add_url_rule('/clientes/editar/<int:id>', view_func=editar_cliente, methods=['GET', 'POST'])
        app.add_url_rule('/clientes/eliminar/<int:id>', view_func=eliminar_cliente)
        app.add_url_rule('/obligaciones', view_func=obligaciones)
        app.add_url_rule('/obligaciones/nueva', view_func=nueva_obligacion, methods=['POST'])
        app.add_url_rule('/obligaciones/editar/<int:id>', view_func=editar_obligacion, methods=['GET', 'POST'])
        app.add_url_rule('/obligaciones/eliminar/<int:id>', view_func=eliminar_obligacion)
        app.add_url_rule('/obligaciones/<int:id>/<estado>', view_func=cambiar_estado)
        app.add_url_rule('/tareas', view_func=tareas, methods=['GET', 'POST'])
        app.add_url_rule('/tareas/completar/<int:id>', view_func=completar_tarea)
        app.add_url_rule('/tareas/eliminar/<int:id>', view_func=eliminar_tarea)
        app.add_url_rule('/config', view_func=config, methods=['GET', 'POST'])
        app.add_url_rule('/plantillas', view_func=plantillas)
        app.add_url_rule('/calendario', view_func=calendario)
        app.add_url_rule('/api/eventos', view_func=api_eventos)
        app.add_url_rule('/exportar/<modelo>', view_func=exportar_datos)
        app.add_url_rule('/importar/clientes', view_func=importar_clientes, methods=['POST'])

    return app

app = create_app()
