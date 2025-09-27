import os
from flask import Flask

# Importamos la función que crea la app y el objeto db
from app import create_app, db

# Creamos una instancia temporal de la app solo para este script
app = create_app()

with app.app_context():
    # Ahora que estamos dentro del contexto de la aplicación,
    # el objeto 'db' sabe a qué base de datos conectarse
    # y tiene acceso a todos los modelos definidos en app.py.
    db.create_all()
    print("✅ Tablas creadas exitosamente en la base de datos de producción.")
