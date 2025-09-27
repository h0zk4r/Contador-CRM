import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from app import db  # Importamos el objeto 'db' y los modelos desde app.py

# Creamos una instancia temporal de la app solo para este script
app = Flask(__name__)

# Configuramos la URI de la base de datos usando la variable de entorno de Render
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL').replace("postgres://", "postgresql://", 1)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

with app.app_context():
    db.create_all()
    print("✅ Tablas creadas exitosamente en la base de datos de producción.")
