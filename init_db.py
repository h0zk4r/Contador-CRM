from app import app, db

# Inicializa la base de datos dentro del contexto de la app
with app.app_context():
    db.create_all()
    print("✅ Base de datos creada correctamente en instance/clientes.db")
