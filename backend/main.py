"""Simple Ecommerce Backend with FastAPI"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy import create_engine, Column, Integer, String, Float, ForeignKey, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from passlib.context import CryptContext
from datetime import datetime, timedelta
import jwt, os

SECRET_KEY = "ecommerce-secret-key-change-in-production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 300

app = FastAPI(title="Ecommerce API")
engine = create_engine("sqlite:///./ecommerce.db", connect_args={"check_same_thread": False})
Base = declarative_base()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/token")

# Models
class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    description = Column(Text)
    price = Column(Float, nullable=False)
    image_url = Column(String(200))
    category = Column(String(50))

class CartItem(Base):
    __tablename__ = "cart_items"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    quantity = Column(Integer, default=1)

class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    total_amount = Column(Float, nullable=False)
    status = Column(String(50), default="pending")
    items_json = Column(Text)

# Tables
Base.metadata.create_all(bind=engine)

# Mock user for JWT (in production use real users table)
USER_DB = {"admin": "admin123", "user1": "pass1", "user2": "pass2"}
SECRET_KEY_BYTES = SECRET_KEY.encode()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode["exp"] = expire
    return jwt.encode(to_encode, SECRET_KEY_BYTES, algorithm=ALGORITHM)

def verify_token(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY_BYTES, algorithms=[ALGORITHM])
        return payload.get("sub")
    except:
        return None

def get_current_user(token: str = Depends(oauth2_scheme)):
    user_id = verify_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return int(user_id)

# Seed products
@app.on_event("startup")
def seed_products():
    db = SessionLocal()
    try:
        products = [
            Product(name="Laptop", description="High performance laptop", price=999.99, image_url="/images/laptop.jpg", category="Electronics"),
            Product(name="Smartphone", description="Latest smartphone model", price=699.99, image_url="/images/phone.jpg", category="Electronics"),
            Product(name="Headphones", description="Wireless headphones", price=149.99, image_url="/images/headphones.jpg", category="Audio"),
            Product(name="Tablet", description="10 inch tablet", price=399.99, image_url="/images/tablet.jpg", category="Electronics"),
            Product(name="Watch", description="Smartwatch", price=249.99, image_url="/images/watch.jpg", category="Wearables"),
        ]
        for p in products:
            if not any(prod.name == p.name for prod in db.query(Product)):
                db.add(p)
        db.commit()
    except Exception as e:
        db.rollback()

# JWT Login endpoint
@app.post("/token")
def login(form_data: OAuth2PasswordRequestForm = Depends()):
    if form_data.username not in USER_DB or pwd_context.verify(form_data.password, USER_DB[form_data.username]) is False:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    access_token = create_access_token(data={"sub": str(len(USER_DB) + 1)})
    return {"access_token": access_token, "token_type": "bearer"}

# Product endpoints
@app.get("/products")
def list_products():
    db = SessionLocal()
    products = db.query(Product).all()
    return [p.dict() for p in products]

@app.get("/products/{product_id}")
def get_product(product_id: int):
    db = SessionLocal()
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product.dict()

@app.post("/products")
def create_product(product: dict):
    db = SessionLocal()
    try:
        new_product = Product(**product)
        db.add(new_product)
        db.commit()
        db.refresh(new_product)
        return new_product.dict()
    finally:
        db.close()

# Cart endpoints
@app.post("/cart/{product_id}")
def add_to_cart(product_id: int):
    user = get_current_user(None)
    db = SessionLocal()
    try:
        product = db.query(Product).filter(Product.id == product_id).first()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        item = db.query(CartItem).filter(CartItem.user_id == user, CartItem.product_id == product_id).first()
        if item:
            item.quantity += 1
        else:
            item = CartItem(user_id=user, product_id=product_id, quantity=1)
        db.add(item)
        db.commit()
        return item.dict()
    finally:
        db.close()

@app.get("/cart")
def get_cart():
    user = get_current_user(None)
    db = SessionLocal()
    cart_items = db.query(CartItem).filter(CartItem.user_id == user).all()
    return [item.dict() for item in cart_items]

@app.delete("/cart/{item_id}")
def remove_from_cart(item_id: int):
    db = SessionLocal()
    try:
        item = db.query(CartItem).filter(CartItem.id == item_id, CartItem.user_id == get_current_user(None)).first()
        if not item:
            raise HTTPException(status_code=404, detail="Cart item not found")
        db.delete(item)
        db.commit()
        return {"message": "Removed from cart"}
    finally:
        db.close()

# Orders endpoint
@app.post("/orders")
def create_order():
    user = get_current_user(None)
    db = SessionLocal()
    try:
        cart_items = db.query(CartItem).filter(CartItem.user_id == user).all()
        if not cart_items:
            raise HTTPException(status_code=400, detail="Cart is empty")
        total = sum(c.quantity * Product(id=c.product_id).price for c in cart_items)
        order = Order(user_id=user, total_amount=round(total, 2), status="pending")
        items_data = [{"product_id": c.product_id, "quantity": c.quantity} for c in cart_items]
        order.items_json = str(items_data)
        db.add(order)
        db.commit()
        return {"order_id": order.id, "total": total}
    finally:
        db.close()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000)
