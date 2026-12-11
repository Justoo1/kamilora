from core.config import config


def activation_email(full_name: str, temp_password: str, activation_link: str) -> str:
    name = full_name or "there"
    return f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2>Welcome to {config.APP_NAME} — Activate Your Account</h2>
        <p>Hi {name},</p>
        <p>An administrator has created an account for you. Use the temporary password below to activate it.</p>
        <p><strong>Temporary Password:</strong></p>
        <pre style="background:#f4f4f4; padding:10px; border-radius:4px; font-size:16px;">{temp_password}</pre>
        <p>
            <a href="{activation_link}"
               style="display:inline-block; padding:12px 24px; background:#4F46E5; color:#fff;
                      text-decoration:none; border-radius:4px; font-weight:bold;">
                Activate Account
            </a>
        </p>
        <p>Or copy this link into your browser:</p>
        <p style="word-break:break-all; color:#4F46E5;">{activation_link}</p>
        <p>This link expires in <strong>1 hour</strong>. If you did not expect this email, please ignore it.</p>
        <hr/>
        <p style="font-size:12px; color:#888;">{config.APP_NAME}</p>
    </body>
    </html>
    """


def otp_email(otp_code: str) -> str:
    return f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2>Your Two-Factor Authentication Code</h2>
        <p>Use the code below to complete your login. It is valid for <strong>5 minutes</strong>.</p>
        <pre style="background:#f4f4f4; padding:16px; border-radius:4px; font-size:28px;
                    letter-spacing:8px; text-align:center;">{otp_code}</pre>
        <p>If you did not request this code, please secure your account immediately.</p>
        <hr/>
        <p style="font-size:12px; color:#888;">{config.APP_NAME}</p>
    </body>
    </html>
    """


def login_otp_email(otp_code: str, valid_minutes: int) -> str:
    """Second step of a password login (LOGIN_OTP_ENABLED)."""
    return f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2>Your sign-in code</h2>
        <p>Enter this code to finish signing in to {config.APP_NAME}. It expires in
           <strong>{valid_minutes} minutes</strong> and can be used once.</p>
        <pre style="background:#f4f4f4; padding:16px; border-radius:4px; font-size:28px;
                    letter-spacing:8px; text-align:center;">{otp_code}</pre>
        <p>If you didn't try to sign in, someone may know your password &mdash;
           change it and contact your administrator.</p>
        <hr/>
        <p style="font-size:12px; color:#888;">{config.APP_NAME}</p>
    </body>
    </html>
    """


def password_reset_email(full_name: str, reset_link: str) -> str:
    name = full_name or "there"
    return f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2>Reset Your Password</h2>
        <p>Hi {name},</p>
        <p>We received a request to reset your password. Click the button below to proceed.</p>
        <p>
            <a href="{reset_link}"
               style="display:inline-block; padding:12px 24px; background:#4F46E5; color:#fff;
                      text-decoration:none; border-radius:4px; font-weight:bold;">
                Reset Password
            </a>
        </p>
        <p>Or copy this link into your browser:</p>
        <p style="word-break:break-all; color:#4F46E5;">{reset_link}</p>
        <p>This link expires in <strong>1 hour</strong>. If you did not request a password reset, you can safely ignore this email.</p>
        <hr/>
        <p style="font-size:12px; color:#888;">{config.APP_NAME}</p>
    </body>
    </html>
    """
