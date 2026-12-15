pipeline {
    agent none
    options {
        skipDefaultCheckout(true)
        disableConcurrentBuilds()
        timestamps()
    }
    parameters {
        choice(name: 'MODE', choices: ['Development', 'Release'],
               description: 'Development: test installers. Release: signed/notarized macOS package and GitHub draft.')
    }
    stages {
        stage('Source') {
            agent { label 'macos-arm64' }
            steps {
                deleteDir()
                checkout scm
                script {
                    env.SOURCE_COMMIT = sh(script: 'git rev-parse HEAD', returnStdout: true).trim()
                    env.RELEASE_VERSION = sh(script: '/opt/homebrew/bin/python3.13 scripts/jenkins/ci.py version', returnStdout: true).trim()
                    currentBuild.description = "v${env.RELEASE_VERSION} ${params.MODE} ${env.SOURCE_COMMIT.take(8)}"
                }
                stash name: 'source', includes: '**/*', excludes: '.git/**'
            }
        }
        stage('Native builds') {
            parallel {
                stage('Windows x64') {
                    agent { label 'windows-x64' }
                    steps {
                        deleteDir()
                        unstash 'source'
                        bat 'py -3.13 scripts\\jenkins\\ci.py build windows %MODE%'
                        stash name: 'windows-installer', includes: 'dist/*'
                    }
                    post {
                        always {
                            junit testResults: 'ci-results/*.xml', allowEmptyResults: true
                        }
                    }
                }
                stage('macOS ARM64') {
                    agent { label 'macmini-signing-test' }
                    steps {
                        deleteDir()
                        unstash 'source'
                        withEnv(['PATH+HOMEBREW=/opt/homebrew/bin:/opt/homebrew/sbin']) {
                            script {
                                if (params.MODE == 'Release') {
                                    withCredentials([string(credentialsId: 'macos-signing-keychain-password', variable: 'KEYCHAIN_PASSWORD')]) {
                                        sh '''
                                            set +x
                                            export AUTOSYNC_MAC_SIGNING_KEYCHAIN="$HOME/Library/Keychains/jenkins-signing.keychain-db"
                                            export AUTOSYNC_MAC_NOTARY_KEYCHAIN="$AUTOSYNC_MAC_SIGNING_KEYCHAIN"
                                            export AUTOSYNC_MAC_NOTARY_PROFILE="SeventhSunStudio-Jenkins-Notary"
                                            export AUTOSYNC_MAC_APP_IDENTITY="Developer ID Application: John Patrick Keil (43KLMT68HV)"
                                            export AUTOSYNC_MAC_INSTALLER_IDENTITY="Developer ID Installer: John Patrick Keil (43KLMT68HV)"
                                            /usr/bin/security unlock-keychain -p "$KEYCHAIN_PASSWORD" "$AUTOSYNC_MAC_SIGNING_KEYCHAIN"
                                            python3.13 scripts/jenkins/ci.py build macos "$MODE"
                                        '''
                                    }
                                } else {
                                    sh 'python3.13 scripts/jenkins/ci.py build macos "$MODE"'
                                }
                            }
                        }
                        stash name: 'macos-installer', includes: 'dist/*'
                    }
                    post {
                        always {
                            junit testResults: 'ci-results/*.xml', allowEmptyResults: true
                        }
                    }
                }
            }
        }
        stage('Collect and verify') {
            agent { label 'macos-arm64' }
            steps {
                deleteDir()
                unstash 'source'
                unstash 'windows-installer'
                unstash 'macos-installer'
                sh '/opt/homebrew/bin/python3.13 scripts/jenkins/ci.py verify "$MODE" "$SOURCE_COMMIT"'
                archiveArtifacts artifacts: 'dist/*,ci-release.json', fingerprint: true
                stash name: 'verified-release', includes: 'dist/*,ci-release.json'
            }
        }
        stage('GitHub Release Draft') {
            when { beforeAgent true; expression { params.MODE == 'Release' } }
            agent { label 'macos-arm64' }
            steps {
                deleteDir()
                unstash 'source'
                unstash 'verified-release'
                withCredentials([string(credentialsId: 'github-release-token', variable: 'GITHUB_TOKEN')]) {
                    sh '/opt/homebrew/bin/python3.13 scripts/jenkins/release_draft.py'
                }
            }
        }
    }
}
