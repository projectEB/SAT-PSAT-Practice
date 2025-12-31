from backend.database import SessionLocal, engine
from backend.models import Base, User

# Ensure tables exist
Base.metadata.create_all(bind=engine)

db = SessionLocal()

# Check if admin already exists to prevent errors
existing_admin = db.query(User).filter(User.username == "admin").first()

if not existing_admin:
    # Create the Super Admin
    admin_user = User(
        username="admin", 
        hashed_password="password123",  # Change this if you want
        is_admin=True
    )
    db.add(admin_user)
    db.commit()
    print("✅ Success! Admin user created.")
    print("Username: admin")
    print("Password: password123")
else:
    print("ℹ️ Admin user already exists.")

db.close()