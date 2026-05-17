"""
Grading Service

Orchestrates the full pipeline: OCR extraction → LLM grading.
"""

import os
from datetime import datetime
from flask import current_app

from models.answer_sheet import AnswerSheet, OCRResult
from models.exam import Exam
from models.evaluation import Evaluation, QuestionEvaluation
from services.ocr_service import OCRService
from services.llm_service import LLMService
from utils.exceptions import ValidationError, NotFoundError


class GradingService:

    @staticmethod
    def process_answer_sheet(answer_sheet_id: str) -> dict:

        sheet = AnswerSheet.objects(id=answer_sheet_id).first()

        if not sheet:
            raise NotFoundError(f"Answer sheet {answer_sheet_id} not found")

        sheet.status = 'processing'
        sheet.add_processing_log('ocr', 'started')

        try:

            file_url = sheet.original_file.url
            upload_folder = current_app.config.get('UPLOAD_FOLDER', './uploads')

            relative = file_url.lstrip('/')

            if relative.startswith('uploads/'):
                relative = relative[len('uploads/'):]

            abs_path = os.path.abspath(
                os.path.join(upload_folder, relative)
            )

            print(f"[OCR] Processing: {abs_path}")

            page_results = OCRService.extract_text(abs_path)

            ocr_entries = []
            total_chars = 0

            for page in page_results:

                entry = OCRResult(
                    page_number=page['page_number'],
                    text=page['text'],
                    confidence=page['confidence'],
                    processed_at=datetime.utcnow()
                )

                ocr_entries.append(entry)

                total_chars += len(page['text'])

            sheet.ocr_results = ocr_entries
            sheet.original_file.pages = len(page_results)

            sheet.status = 'ocr_completed'

            sheet.add_processing_log(
                'ocr',
                'completed',
                {
                    'pages': len(page_results),
                    'characters': total_chars
                }
            )

            sheet.save()

            print("[OCR] Completed")

            return {
                'answer_sheet_id': str(sheet.id),
                'status': 'ocr_completed'
            }

        except Exception as e:

            print(f"[OCR ERROR] {str(e)}")

            sheet.status = 'failed'

            sheet.add_processing_log(
                'ocr',
                'failed',
                {
                    'error': str(e)
                }
            )

            sheet.save()

            return {
                'answer_sheet_id': str(sheet.id),
                'status': 'failed',
                'error': str(e)
            }

    @staticmethod
    def process_exam_sheets(exam_id: str) -> dict:

        exam = Exam.objects(id=exam_id).first()

        if not exam:
            raise NotFoundError(f"Exam {exam_id} not found")

        sheets = AnswerSheet.objects(
            exam_id=exam,
            status__in=['uploaded', 'failed']
        )

        results = []

        processed = 0
        failed = 0

        for sheet in sheets:

            result = GradingService.process_answer_sheet(
                str(sheet.id)
            )

            results.append(result)

            if result['status'] == 'ocr_completed':
                processed += 1
            else:
                failed += 1

        return {
            'exam_id': exam_id,
            'processed': processed,
            'failed': failed,
            'results': results
        }

    @staticmethod
    def grade_answer_sheet(answer_sheet_id: str) -> dict:

        sheet = AnswerSheet.objects(id=answer_sheet_id).first()

        if not sheet:
            raise NotFoundError(
                f"Answer sheet {answer_sheet_id} not found"
            )

        exam = Exam.objects(id=sheet.exam_id.id).first()

        if not exam:
            raise NotFoundError("Exam not found")

        if not sheet.ocr_results:
            raise ValidationError("OCR not completed")

        print("[GRADING] Started")

        # OCR text
        ocr_text = "\n".join(
            ocr.text for ocr in sheet.ocr_results if ocr.text
        )

        # FIXED FALLBACK
        parsed_answers = []

        if (
            exam.model_answer
            and exam.model_answer.parsed_answers
        ):

            parsed_answers = [
                {
                    'question_number': pa.question_number,
                    'max_marks': pa.max_marks,
                    'answer_text': pa.answer_text or '',
                    'keywords': pa.keywords or [],
                    'concepts': pa.concepts or [],
                }
                for pa in exam.model_answer.parsed_answers
            ]

        else:

            model_text = ""

            try:

                if (
                    exam.model_answer
                    and exam.model_answer.ocr_results
                ):

                    model_text = "\n".join(
                        ocr.text
                        for ocr in exam.model_answer.ocr_results
                        if ocr.text
                    )

            except Exception:
                model_text = "Default model answer"

            parsed_answers = [
                {
                    'question_number': 1,
                    'max_marks': exam.max_marks or 10,
                    'answer_text': model_text,
                    'keywords': model_text.lower().split(),
                    'concepts': []
                }
            ]

        strictness = 'moderate'

        try:

            llm_results = LLMService.grade_full_sheet(
                ocr_text=ocr_text,
                parsed_answers=parsed_answers,
                strictness=strictness
            )

            question_evals = []

            total_awarded = 0
            total_max = 0
            total_confidence = 0

            for r in llm_results:

                qe = QuestionEvaluation(
                    question_number=r['question_number'],
                    max_marks=r['max_marks'],
                    marks_awarded=r['marks_awarded'],
                    feedback=r['feedback'],
                    confidence=r['confidence'],
                    keywords_found=r.get('keywords_found', []),
                    keywords_missing=r.get('keywords_missing', []),
                    concepts_covered=r.get('concepts_covered', []),
                    concepts_missing=r.get('concepts_missing', [])
                )

                question_evals.append(qe)

                total_awarded += r['marks_awarded']
                total_max += r['max_marks']
                total_confidence += r['confidence']

            percentage = 0

            if total_max > 0:
                percentage = (
                    total_awarded / total_max
                ) * 100

            avg_confidence = 0

            if len(llm_results) > 0:
                avg_confidence = (
                    total_confidence / len(llm_results)
                )

            evaluation = Evaluation.objects(
                answer_sheet_id=sheet
            ).first()

            if not evaluation:

                evaluation = Evaluation(
                    answer_sheet_id=sheet,
                    exam_id=exam
                )

            evaluation.question_evaluations = question_evals

            evaluation.total_marks_awarded = round(
                total_awarded,
                2
            )

            evaluation.total_max_marks = round(
                total_max,
                2
            )

            evaluation.percentage = round(
                percentage,
                2
            )

            evaluation.overall_confidence = round(
                avg_confidence,
                2
            )

            evaluation.overall_feedback = (
                f"Scored {total_awarded}/{total_max}"
            )

            evaluation.strictness = strictness
            evaluation.status = 'completed'
            evaluation.graded_at = datetime.utcnow()

            evaluation.save()

            # IMPORTANT FIX
            sheet.status = 'graded'
            sheet.score = round(percentage, 2)

            sheet.add_processing_log(
                'grading',
                'completed',
                {
                    'percentage': percentage
                }
            )

            sheet.save()

            print("[GRADING] Completed")

            return {
                'answer_sheet_id': str(sheet.id),
                'status': 'graded',
                'percentage': round(percentage, 2)
            }

        except Exception as e:

            print(f"[GRADING ERROR] {str(e)}")

            import traceback
            traceback.print_exc()

            sheet.status = 'failed'

            sheet.add_processing_log(
                'grading',
                'failed',
                {
                    'error': str(e)
                }
            )

            sheet.save()

            return {
                'answer_sheet_id': str(sheet.id),
                'status': 'failed',
                'error': str(e)
            }

    @staticmethod
    def grade_exam_sheets(exam_id: str) -> dict:

        exam = Exam.objects(id=exam_id).first()

        if not exam:
            raise NotFoundError(f"Exam {exam_id} not found")

        sheets = AnswerSheet.objects(
            exam_id=exam,
            status__in=[
                'ocr_completed',
                'processing',
                'failed'
            ]
        )

        results = []

        graded = 0
        failed = 0

        for sheet in sheets:

            result = GradingService.grade_answer_sheet(
                str(sheet.id)
            )

            results.append(result)

            if result['status'] == 'graded':
                graded += 1
            else:
                failed += 1

        return {
            'exam_id': exam_id,
            'graded': graded,
            'failed': failed,
            'results': results
        }