import os
import secrets
from dotenv import load_dotenv
from fastapi import Depends , HTTPException
from fastapi.security import HTTPAuthorizationCredentials , HTTPBearer

load_dotenv()

security = HTTPBearer(
    scheme_name="AdminBearerToken",
    bearerFormat="token",
    description="Enter admin bearer token to access protected scoring routes"
)

def verify_admin(credentials : HTTPAuthorizationCredentials = Depends(security)):
    expected_token = os.getenv("ADMIN_TOKEN")
    if not expected_token or not secrets.compare_digest(credentials.credentials , expected_token):
        raise HTTPException(status_code = 403 , detail="Admin not authorised")
    return True