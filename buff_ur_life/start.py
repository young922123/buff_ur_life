import anthropic

client = anthropic.Anthropic()

# Upload the zip
f = client.beta.files.upload(file=open("buff_ur_life.zip", "rb"))

# Create a new session with the zip attached and the first message already sent
session = client.beta.sessions.create(
    agent="agent_01ST85M9s8QDFayMv1XqNzEG",
    environment_id="env_01GQT7Pq54XoV7GGDHG29HS3",
    resources=[{"type": "file", "file_id": f.id, "mount_path": "/buff_ur_life.zip"}],
    initial_events=[{
        "type": "user.message",
        "content": [{"type": "text", "text":
            "My app is the zip at /mnt/session/uploads/buff_ur_life.zip. "
            "Unzip it, look at the code, and make the promo video. "
            "The app is called buff_ur_life. this app is for those with bad time management. the ai arranges your achedule for you, has interactive virtual pets, and a social platform where you can share or view other people's good emotions and find mutual free time in your shedules"
        }],
    }],
)
print(session.id)
print(f"https://platform.claude.com/workspaces/default/agents/sessions/{session.id}")