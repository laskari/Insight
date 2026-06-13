from gradio_client import Client, handle_file

client = Client("https://e0258fd4c53a1ab148.gradio.live")
result = client.predict(
    handle_file("https://raw.githubusercontent.com/gradio-app/gradio/main/test/test_files/bus.png"),
    "person",
    fn_index=0
)
print(result)
