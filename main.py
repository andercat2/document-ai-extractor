from pathlib import Path

from passport_automation.onec_integration import OneCIntegrationConfig, send_onec_exchange_package
from passport_automation.pipeline import build_arg_parser, run_pipeline


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()

    input_dir = Path(args.input_dir).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()

    summary = run_pipeline(
        input_dir=input_dir,
        output_dir=output_dir,
        render_scale=args.render_scale,
        skip_regex=args.skip_regex,
        ocr_backend=args.ocr_backend,
    )

    transfer_result = None
    if args.one_c_auto_send:
        transfer_result = send_onec_exchange_package(
            output_dir=output_dir,
            config=OneCIntegrationConfig(
                endpoint=args.one_c_endpoint,
                username=args.one_c_username,
                password=args.one_c_password,
                token=args.one_c_token,
                timeout_seconds=args.one_c_timeout,
                verify_ssl=not args.one_c_disable_ssl_verify,
                send_format=args.one_c_send_format,
            ),
        )

    print(f"Processed documents: {summary['documents_processed']}")
    print(f"Flagged for review: {summary['documents_flagged']}")
    print(f"Processed cabinets: {summary['cabinets_processed']}")
    print(f"Output directory: {output_dir}")
    print(f"Report HTML: {summary['report_html']}")
    print(f"1C CSV: {summary['documents_for_1c_csv']}")
    print(f"1C exchange JSON: {summary['onec_exchange_json']}")
    print(f"1C exchange ZIP: {summary['onec_exchange_zip']}")
    print(f"1C exchange log: {summary['onec_exchange_log']}")
    print(f"Stamped PDFs: {summary['stamped_pdfs_dir']}")
    print(f"OCR backend: {summary['ocr_backend']}")
    if transfer_result:
        print(f"1C send success: {transfer_result.success}")
        print(f"1C status code: {transfer_result.status_code}")
        print(f"1C endpoint: {transfer_result.endpoint}")
        print(f"1C package sent: {transfer_result.package_path}")


if __name__ == "__main__":
    main()
