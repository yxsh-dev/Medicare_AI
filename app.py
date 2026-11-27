
import json

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
    jsonify,
    Response,
    stream_with_context
)

from flask_bcrypt import Bcrypt
from google import genai
from google.genai import types

from backend.database import get_db_connection
from config import Config


# =====================================
# FLASK CONFIGURATION
# =====================================

app = Flask(__name__)
app.config["SECRET_KEY"] = Config.SECRET_KEY

bcrypt = Bcrypt(app)


# =====================================
# GEMINI AI CONFIGURATION
# =====================================

gemini_client = None

if Config.GEMINI_API_KEY:
    gemini_client = genai.Client(
        api_key=Config.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=90000)
    )

GEMINI_MODEL = "gemini-3.5-flash-lite"


# =====================================
# HOME PAGE
# =====================================

@app.route("/")
def home():
    return render_template("index.html")


# =====================================
# USER REGISTRATION
# =====================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        confirm_password = request.form["confirm_password"]

        if not username or not email or not password:
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("register"))

        if password != confirm_password:
            flash("Passwords do not match!", "error")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return redirect(url_for("register"))

        connection = None
        cursor = None

        try:
            connection = get_db_connection()
            cursor = connection.cursor(dictionary=True)

            cursor.execute(
                "SELECT id FROM users WHERE email = %s",
                (email,)
            )

            if cursor.fetchone():
                flash("Email already registered!", "error")
                return redirect(url_for("register"))

            hashed_password = bcrypt.generate_password_hash(
                password
            ).decode("utf-8")

            cursor.execute(
                """
                INSERT INTO users (username, email, password_hash)
                VALUES (%s, %s, %s)
                """,
                (username, email, hashed_password)
            )

            connection.commit()

            flash(
                "Account created successfully! Please log in.",
                "success"
            )

            return redirect(url_for("login"))

        except Exception as error:
            if connection:
                connection.rollback()

            print("Registration error:", error)

            flash("Something went wrong. Please try again.", "error")
            return redirect(url_for("register"))

        finally:
            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template("register.html")


# =====================================
# USER LOGIN
# =====================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form["email"].strip().lower()
        password = request.form["password"]

        connection = None
        cursor = None

        try:
            connection = get_db_connection()
            cursor = connection.cursor(dictionary=True)

            cursor.execute(
                """
                SELECT id, username, email, password_hash
                FROM users
                WHERE email = %s
                """,
                (email,)
            )

            user = cursor.fetchone()

            if user and bcrypt.check_password_hash(
                user["password_hash"], password
            ):

                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]

                flash(
                    "Login successful! Welcome to MEDICARE AI.",
                    "success"
                )

                return redirect(url_for("dashboard"))

            flash("Invalid email or password.", "error")
            return redirect(url_for("login"))

        except Exception as error:
            print("Login error:", error)

            flash("Something went wrong. Please try again.", "error")
            return redirect(url_for("login"))

        finally:
            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template("login.html")


# =====================================
# USER DASHBOARD
# =====================================

@app.route("/dashboard")
def dashboard():

    if "user_id" not in session:
        flash("Please log in to continue.", "error")
        return redirect(url_for("login"))

    return render_template(
        "dashboard.html",
        username=session["username"]
    )


# =====================================
# CHAT PAGE
# =====================================

@app.route("/chat")
def chat():

    if "user_id" not in session:
        flash("Please log in to continue.", "error")
        return redirect(url_for("login"))

    return render_template("chat.html")


# =====================================
# GEMINI STREAMING CHAT API
# =====================================

@app.route("/api/chat", methods=["POST"])
def chat_api():

    if "user_id" not in session:
        return jsonify({
            "error": "Please log in to continue."
        }), 401

    if not gemini_client:
        return jsonify({
            "error": "Gemini API key is missing. Please check your .env file."
        }), 503

    data = request.get_json(silent=True) or {}
    user_message = data.get("message", "")

    if not isinstance(user_message, str):
        return jsonify({"error": "Invalid message."}), 400

    user_message = user_message.strip()

    if not user_message:
        return jsonify({"error": "Please enter a message."}), 400

    if len(user_message) > 4000:
        return jsonify({
            "error": "Your message is too long. Please keep it under 4000 characters."
        }), 400

    system_instruction = """
    You are MEDICARE AI, a friendly health information assistant.

    Your responsibilities:
    1. Provide clear and simple general health information.
    2. Ask relevant follow-up questions when more information is needed.
    3. Explain common symptoms and possible general causes without claiming certainty.
    4. Suggest safe general wellness steps where appropriate.
    5. Encourage users to consult qualified healthcare professionals.

    IMPORTANT SAFETY RULES:
    - Never claim to diagnose a medical condition.
    - Never prescribe medicines or recommend prescription dosages.
    - Never replace a doctor or emergency medical professional.
    - If a user describes possible emergency symptoms such as chest pain,
      severe breathing difficulty, stroke signs, or unconsciousness,
      advise them to seek emergency medical care immediately.
    - Do not provide false reassurance.
    - Be respectful, supportive, and easy to understand.
    - Do not ask users to share unnecessary personal information.
    """

    def generate():

        try:
            stream = gemini_client.models.generate_content_stream(
                model=GEMINI_MODEL,
                contents=[
                    system_instruction,
                    "User message: " + user_message
                ]
            )

            for chunk in stream:
                text = chunk.text

                if text:
                    yield "data: " + json.dumps({
                        "text": text
                    }) + "\n\n"

            yield "data: " + json.dumps({
                "done": True
            }) + "\n\n"

        except Exception as error:
            print("Gemini streaming error:", error)

            error_message = str(error)

            if "503" in error_message or "UNAVAILABLE" in error_message:
                friendly_message = (
                    "Our AI assistant is temporarily busy. Please try again in a minute."
                )
            elif "504" in error_message or "DEADLINE_EXCEEDED" in error_message:
                friendly_message = (
                    "The AI response took too long. Please try again."
                )
            else:
                friendly_message = (
                    "Something went wrong while generating the response."
                )

            yield "data: " + json.dumps({
                "error": friendly_message
            }) + "\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )


# =====================================
# USER LOGOUT
# =====================================

@app.route("/logout")
def logout():

    session.clear()

    flash("You have been logged out successfully.", "success")

    return redirect(url_for("login"))


# =====================================
# RUN APPLICATION
# =====================================

if __name__ == "__main__":
    app.run(debug=True, threaded=True)
