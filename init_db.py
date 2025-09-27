import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
# Importamos los modelos y el objeto db directamente
from app import db, Cliente, Obligacion, Tarea, Configuracion, User

# Creamos una instancia temporal de la app solo para este script
app = Flask(__name__)

# Configuramos la URI de la base de datos usando la variable de entorno de Render
db_uri = os.environ.get('DATABASE_URL')
if db_uri and db_uri.startswith("postgres://"):
    db_uri = db_uri.replace("postgres://", "postgresql://", 1)
app.config['SQLALCHEMY_DATABASE_URI'] = db_uri
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

with app.app_context():
    db.create_all()
    print("✅ Tablas creadas exitosamente en la base de datos de producción.")
