
import os

token_per_video = os.getenv("VIDEO_TOKEN")
token_per_quiz = os.getenv("QUIZ_TOKEN")
token_per_summary = os.getenv("SUMMARY_TOKEN")
token_per_podcast = os.getenv("PODCAST_TOKEN")

def check_usr_balance(user_id):
    #send request to rev cat to get user token balance  
    pass

def cal_pdf_chunks(pdf_path): 
    #extarct the text from the pdf and chunk the text in 500 words
    return the number of chunks
    
def calculate_cost(number_of_chunks: int, user_id:int, pdf_path):
    cal_pdf_chunks(pdf_path)
    i = sum(token_per_podcast,token_per_quiz,token_per_summary,token_per_video)
    total_token = i * number_of_chunks
    return total_token 