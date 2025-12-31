import google.generativeai as genai

# Make sure to set your key!
genai.configure(api_key="AIzaSyCixs--UWoc311CSv5nvv1NKtMrhFFbQ3o")

print("My Available Models:")
for m in genai.list_models():
    if 'generateContent' in m.supported_generation_methods:
        # This prints the EXACT string you need to use in app.py
        print(f"- {m.name}")