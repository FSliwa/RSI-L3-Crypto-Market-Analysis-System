import os
import subprocess

target_pub_part = "IGOslw"
workspace_root = "/Users/filipsliwa/Desktop/ASE BOT"

print(f"Searching for private key generating: {target_pub_part} in {workspace_root}")

possible_keys = []

for root, dirs, files in os.walk(workspace_root):
    if "node_modules" in root or ".git" in root or ".venv" in root:
        continue
    
    for file in files:
        filepath = os.path.join(root, file)
        # Skip large files or binaries
        try:
            if os.path.getsize(filepath) > 10000:
                continue
                
            with open(filepath, 'r', errors='ignore') as f:
                content = f.read()
                if "BEGIN OPENSSH PRIVATE KEY" in content or "BEGIN RSA PRIVATE KEY" in content:
                    possible_keys.append(filepath)
        except:
            pass

print(f"Found {len(possible_keys)} potential private key files.")

for key_file in possible_keys:
    print(f"Checking {key_file}...")
    try:
        # Use ssh-keygen -y -f filename to get pub key
        # Must copy to a temp file with strict permissions first if needed, 
        # but ssh-keygen might complain about permissions.
        # simpler to just run it.
        result = subprocess.run(
            ["ssh-keygen", "-y", "-f", key_file], 
            capture_output=True, 
            text=True,
            input="\n" # In case of passphrase
        )
        if result.returncode == 0:
            pub_key = result.stdout.strip()
            if target_pub_part in pub_key:
                print(f"SUCCESS! Found matching key: {key_file}")
                print(f"Pub key: {pub_key}")
            else:
                print(f"No match. Pub: {pub_key[:20]}...")
        else:
            print(f"Error reading key: {result.stderr}")
    except Exception as e:
        print(f"Exception checking key: {e}")
