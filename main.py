# ----------- IMPORTS -----------
import streamlit as st
from rembg import remove
from PIL import Image
import io
import os
import cv2
import numpy as np
import mediapipe as mp

# ----------- FOLDERS -----------
UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
TRANSPARENT_IMAGE_PATH = os.path.join(UPLOAD_FOLDER, "image1.png")

# ----------- BACKGROUND REMOVAL FUNCTION -----------
def remove_background_and_save(pil_image, save_path=TRANSPARENT_IMAGE_PATH):
    img_bytes = io.BytesIO()
    pil_image.save(img_bytes, format="PNG")
    result = remove(img_bytes.getvalue())
    transparent_image = Image.open(io.BytesIO(result)).convert("RGBA")
    transparent_image.save(save_path)
    return transparent_image

# ----------- VIRTUAL TRY-ON CLASS -----------
class VirtualTryOn:
    def __init__(self, cloth_path=TRANSPARENT_IMAGE_PATH):
        self.cloth_path = cloth_path
        
        # MediaPipe Pose (working approach from your reference code)
        self.mp_pose = mp.solutions.pose
        self.pose = self.mp_pose.Pose(static_image_mode=False, min_detection_confidence=0.5)
        self.mp_drawing = mp.solutions.drawing_utils
        
        # Load cloth
        self.cloth = cv2.imread(self.cloth_path, cv2.IMREAD_UNCHANGED)
        if self.cloth is None:
            raise ValueError(f"Cannot load cloth image from {self.cloth_path}")
        self.cloth_keypoints = self._detect_cloth_keypoints(self.cloth)

    def _detect_cloth_keypoints(self, cloth):
        if cloth.shape[2] == 4:
            alpha = cloth[:, :, 3]
        else:
            alpha = cv2.cvtColor(cloth, cv2.COLOR_BGR2GRAY)
        _, binary = cv2.threshold(alpha, 1, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            raise ValueError("No contours found in cloth image")
        x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
        keypoints = {
            'left_shoulder': (x + int(w*0.2), y + int(h*0.1)),
            'right_shoulder': (x + int(w*0.8), y + int(h*0.1)),
            'left_hem': (x + int(w*0.2), y + h),
            'right_hem': (x + int(w*0.8), y + h)
        }
        return keypoints

    def warp_cloth(self, body_landmarks, frame):
        cloth_shoulder_width = np.linalg.norm(
            np.array(self.cloth_keypoints['left_shoulder']) - np.array(self.cloth_keypoints['right_shoulder'])
        )
        body_shoulder_width = np.linalg.norm(
            np.array(body_landmarks['left_shoulder']) - np.array(body_landmarks['right_shoulder'])
        )
        scale_factor = body_shoulder_width / cloth_shoulder_width

        new_width = int(self.cloth.shape[1] * scale_factor)
        new_height = int(self.cloth.shape[0] * scale_factor)
        cloth_resized = cv2.resize(self.cloth, (new_width, new_height), interpolation=cv2.INTER_CUBIC)

        src_points = np.float32([
            [self.cloth_keypoints['left_shoulder'][0]*scale_factor, self.cloth_keypoints['left_shoulder'][1]*scale_factor],
            [self.cloth_keypoints['right_shoulder'][0]*scale_factor, self.cloth_keypoints['right_shoulder'][1]*scale_factor],
            [self.cloth_keypoints['left_hem'][0]*scale_factor, self.cloth_keypoints['left_hem'][1]*scale_factor],
            [self.cloth_keypoints['right_hem'][0]*scale_factor, self.cloth_keypoints['right_hem'][1]*scale_factor]
        ])

        dst_points = np.float32([
            body_landmarks['left_shoulder'],
            body_landmarks['right_shoulder'],
            [body_landmarks['left_hip'][0], body_landmarks['left_hip'][1]],
            [body_landmarks['right_hip'][0], body_landmarks['right_hip'][1]]
        ])

        M = cv2.getPerspectiveTransform(src_points, dst_points)
        output_h, output_w = frame.shape[:2]
        warped_cloth = cv2.warpPerspective(cloth_resized, M, (output_w, output_h),
                                           flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(0,0,0,0))
        return warped_cloth

    def blend(self, frame, warped_cloth):
        if warped_cloth.shape[2] == 4:
            alpha = warped_cloth[:, :, 3] / 255.0
            alpha = np.stack([alpha, alpha, alpha], axis=2)
            cloth_rgb = warped_cloth[:, :, :3]
            blended = (alpha * cloth_rgb + (1 - alpha) * frame).astype(np.uint8)
            return blended
        else:
            return frame

    def estimate_size(self, shoulder_width):
        """Estimate T-shirt size based on shoulder width (pixels, approximate)"""
        if shoulder_width < 100:
            return "S"
        elif shoulder_width < 130:
            return "M"
        elif shoulder_width < 160:
            return "L"
        elif shoulder_width < 190:
            return "XL"
        elif shoulder_width < 220:
            return "XXL"
        else:
            return "XXXL"

    def draw_body_landmarks(self, frame, body_landmarks):
        # Red dots for key points
        for pt in body_landmarks.values():
            cv2.circle(frame, pt, 5, (0, 0, 255), -1)

        # Green lines for body structure
        cv2.line(frame, body_landmarks['left_shoulder'], body_landmarks['right_shoulder'], (144, 238, 144), 2)
        cv2.line(frame, body_landmarks['left_hip'], body_landmarks['right_hip'], (144, 238, 144), 2)
        cv2.line(frame, body_landmarks['left_shoulder'], body_landmarks['left_hip'], (144, 238, 144), 2)
        cv2.line(frame, body_landmarks['right_shoulder'], body_landmarks['right_hip'], (144, 238, 144), 2)

        # Calculate measurements
        shoulder_width = np.linalg.norm(
            np.array(body_landmarks['left_shoulder']) - np.array(body_landmarks['right_shoulder'])
        )
        torso_height = np.linalg.norm(
            np.array([
                (body_landmarks['left_shoulder'][0] + body_landmarks['right_shoulder'][0]) // 2,
                (body_landmarks['left_shoulder'][1] + body_landmarks['right_shoulder'][1]) // 2
            ]) - np.array([
                (body_landmarks['left_hip'][0] + body_landmarks['right_hip'][0]) // 2,
                (body_landmarks['left_hip'][1] + body_landmarks['right_hip'][1]) // 2
            ])
        )
        size = self.estimate_size(shoulder_width)

        # Display measurements on frame
        cv2.putText(frame, f"Shoulder width: {int(shoulder_width)} px", 
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        cv2.putText(frame, f"Torso height: {int(torso_height)} px", 
                    (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        cv2.putText(frame, f"Suggested size: {size}", 
                    (10, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        
        return shoulder_width, torso_height, size

    def run(self, frame):
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        results = self.pose.process(frame_rgb)
        h, w = frame.shape[:2]

        measurements = None

        if results.pose_landmarks:
            landmarks = results.pose_landmarks.landmark
            body_landmarks = {
                'left_shoulder': (int(landmarks[11].x * w), int(landmarks[11].y * h)),
                'right_shoulder': (int(landmarks[12].x * w), int(landmarks[12].y * h)),
                'left_hip': (int(landmarks[23].x * w), int(landmarks[23].y * h)),
                'right_hip': (int(landmarks[24].x * w), int(landmarks[24].y * h)),
            }

            # Draw body landmarks and measurements
            shoulder_width, torso_height, size = self.draw_body_landmarks(frame, body_landmarks)
            measurements = {
                'shoulder_width': int(shoulder_width),
                'torso_height': int(torso_height),
                'size': size
            }

            # Warp and blend cloth
            warped_cloth = self.warp_cloth(body_landmarks, frame)
            frame = self.blend(frame, warped_cloth)

        return frame, measurements

    def __del__(self):
        if hasattr(self, 'pose'):
            self.pose.close()

# ----------- STREAMLIT UI -----------
st.set_page_config(page_title="Virtual Try-On", page_icon="🧥", layout="wide")

st.title(" Virtual Try-On with Size Detection")

col1, col2 = st.columns([2, 1])

with col1:
    uploaded_file = st.file_uploader("Upload Shirt Image", type=["png", "jpg", "jpeg"])
    if uploaded_file:
        with st.spinner("Removing background..."):
            try:
                original_image = Image.open(uploaded_file).convert("RGB")
                transparent_person = remove_background_and_save(original_image, TRANSPARENT_IMAGE_PATH)
                st.image(transparent_person, caption="Transparent Cloth Ready", width=300)
                st.success(" Background removed! Ready for try-on.")
            except Exception as e:
                st.error(f"Error processing image: {e}")

with col2:
    st.markdown("###  Size Guide")
    st.markdown("""
    - **S**: Shoulder < 100px
    - **M**: Shoulder 100-130px
    - **L**: Shoulder 130-160px
    - **XL**: Shoulder 160-190px
    - **XXL**: Shoulder 190-220px
    - **XXXL**: Shoulder > 220px
    """)

st.markdown("---")

use_camera = st.checkbox(" Start Virtual Try-On Camera")

if use_camera:
    if not os.path.exists(TRANSPARENT_IMAGE_PATH):
        st.warning(" Please upload a shirt image first.")
    else:
        try:
            app = VirtualTryOn(cloth_path=TRANSPARENT_IMAGE_PATH)
            
            col_cam, col_stats = st.columns([3, 1])
            
            with col_cam:
                st_frame = st.empty()
            
            with col_stats:
                st.markdown("###  Live Measurements")
                stats_placeholder = st.empty()
            
            cam = cv2.VideoCapture(0)
            
            if not cam.isOpened():
                st.error(" Cannot access camera. Please check permissions.")
            else:
                st.info(" Camera active. Uncheck the box to stop.")

                while use_camera:
                    ret, frame = cam.read()
                    if not ret:
                        st.error(" Cannot read from camera")
                        break
                    
                    frame = cv2.resize(frame, (640, 480))
                    result_frame, measurements = app.run(frame)
                    
                    # Display the frame
                    st_frame.image(cv2.cvtColor(result_frame, cv2.COLOR_BGR2RGB), channels="RGB")
                    
                    # Display measurements
                    if measurements:
                        stats_placeholder.markdown(f"""
                        **Shoulder Width:** {measurements['shoulder_width']} px  
                        **Torso Height:** {measurements['torso_height']} px  
                        **Suggested Size:** `{measurements['size']}`
                        """)
                
                cam.release()
                st.success(" Camera stopped.")
        except Exception as e:
            st.error(f" Error: {str(e)}")
            import traceback
            st.code(traceback.format_exc())