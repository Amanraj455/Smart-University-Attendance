from deepface import DeepFace
import numpy as np


def generate_embedding(image_path):
    result = DeepFace.represent(
        img_path=image_path,
        model_name="Facenet512",
        detector_backend="opencv",
        enforce_detection=True
    )

    return np.array(result[0]["embedding"])


def compare_faces(embedding1, embedding2, threshold=0.40):
    embedding1 = np.array(embedding1)
    embedding2 = np.array(embedding2)

    distance = np.linalg.norm(embedding1 - embedding2)

    return distance < threshold, distance


if __name__ == "__main__":
    print("Face engine loaded successfully!")