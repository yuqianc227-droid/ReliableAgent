
import tiktoken

tokenizer = tiktoken.get_encoding("o200k_base")

texts = [
    "Hello, world!",
    "你好，世界！",
    "我购买的耳机可以退货吗？",
    "unhappiness",
    "order_id = 'A102'",
    "1234567890",
    "😊"
]

for text in texts:
    token_ids = tokenizer.encode(text)

    print("原始文本:", text)
    print("字符数量:", len(text))
    print("Token IDs:", token_ids)
    print("Token 数量:", len(token_ids))
    print("解码结果:", tokenizer.decode(token_ids))

    print("各 Token 对应的字节:")
    for token_id in token_ids:
        print(
            token_id,
            tokenizer.decode_single_token_bytes(token_id)
        )

    print("-" * 40)
