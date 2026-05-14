import requests
import json

def test_model(model, prompt):
    print(f"Testing {model}...")
    try:
        r = requests.post("http://localhost:11434/api/generate", 
                          json={"model": model, "prompt": prompt, "stream": False},
                          timeout=30)
        if r.status_code == 200:
            print(f"  [OK] {model} responded: {r.json().get('response', '').strip()[:50]}...")
            return True
        else:
            print(f"  [FAILED] {model} status code: {r.status_code}")
    except Exception as e:
        print(f"  [ERROR] {model}: {e}")
    return False

if __name__ == "__main__":
    t1 = test_model("mistral", "Hello, are you ready to organize files?")
    t2 = test_model("llava", "Describe this image: [test prompt]")
    
    if t1 and t2:
        print("\nAll AI models are routed and functional.")
    else:
        print("\nSome models failed. Check Ollama status.")
